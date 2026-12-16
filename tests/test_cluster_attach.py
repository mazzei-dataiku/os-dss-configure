"""Guarded attach tests with fake SDK responses; never contact DSS or AWS."""
from tests import ROOT
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
import tempfile
from unittest.mock import MagicMock, patch

from dss_configure import cli as dss_configure
from dss_configure.lib.client import bounded_requests
from dss_configure.lib.cluster_diagnostics import diagnose
from dss_configure.lib.config import Config, ConfigureError
from dss_configure.lib.runlog import RunLog
from dss_configure.tasks.clusters import attach_cluster, cluster_id_from_definition, EKS_ATTACH_TYPE


class AttachTests(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock(spec=['_session', 'get_cluster', 'create_cluster', 'list_clusters'])
        self.client._session = SimpleNamespace(request=MagicMock())
        self.request = self.client._session.request
        self.cluster = MagicMock(spec=['get_settings', 'get_status', 'start', 'stop', 'delete'])
        self.client.get_cluster.return_value = self.cluster
        self.client.list_clusters.return_value = [{'id': 'registered-id'}]
        self.settings = {'type': EKS_ATTACH_TYPE, 'architecture': 'KUBERNETES',
                         'params': {'config': {'clusterId': 'gui-corrected-name'}}}
        self.cluster.get_settings.return_value.get_raw.return_value = self.settings
        self.log = MagicMock()
        self.set_states('NONE', 'RUNNING')

    def set_states(self, *states):
        self.cluster.get_status.side_effect = [SimpleNamespace(get_raw=lambda state=state: {'state': state}) for state in states]

    def attempt(self):
        result = attach_cluster(self.client, 'registered-id', self.log, timeout=45)
        self.client.create_cluster.assert_not_called()
        self.cluster.stop.assert_not_called()
        self.cluster.delete.assert_not_called()
        self.cluster.get_settings.return_value.save.assert_not_called()
        self.assertIs(self.client._session.request, self.request)
        return result

    def test_one_start_call_and_running_verification(self):
        result = self.attempt()
        self.assertEqual(result['status'], 'attached')
        self.cluster.start.assert_called_once_with()
        self.client.get_cluster.assert_called_once_with('registered-id')
        self.assertEqual(self.cluster.get_status.call_count, 2)
        self.assertEqual(self.settings['params']['config']['clusterId'], 'gui-corrected-name')

    def test_already_running_does_not_start_again(self):
        self.set_states('RUNNING')
        self.assertEqual(self.attempt()['status'], 'already_running')
        self.cluster.start.assert_not_called()

    def test_transition_or_unknown_state_does_not_send_start(self):
        for state in ('STARTING', 'STOPPING', 'UNKNOWN', None):
            with self.subTest(state=state):
                self.set_states(state)
                self.assertEqual(self.attempt()['status'], 'attach_not_attempted')
                self.cluster.start.assert_not_called()

    def test_creation_type_or_wrong_architecture_cannot_be_started(self):
        for settings in ({'type': 'pycluster_eks-clusters_create-eks-cluster', 'architecture': 'KUBERNETES'},
                         {'type': EKS_ATTACH_TYPE, 'architecture': 'HADOOP'}):
            with self.subTest(settings=settings):
                self.set_states('NONE')
                self.cluster.get_settings.return_value.get_raw.return_value = settings
                self.assertEqual(self.attempt()['warning']['code'], 'unsupported_cluster_type')
                self.cluster.start.assert_not_called()

    def test_failed_aws_lookup_logs_fixed_reason_without_provider_body(self):
        self.cluster.start.side_effect = RuntimeError('ResourceNotFoundException: cluster does not exist; password=secret-value token=dkuaps-private-value')
        result = self.attempt()
        self.assertEqual(result['status'], 'attach_failed')
        self.assertEqual(result['warning']['code'], 'eks_cluster_not_found')
        self.cluster.start.assert_called_once()
        output = repr(self.log.record.call_args_list) + json.dumps(result)
        self.assertNotIn('secret-value', output)
        self.assertNotIn('dkuaps-private-value', output)
        self.assertIn('Administration > Clusters', result['next'])

    def test_actual_persistent_log_excludes_provider_secrets(self):
        self.cluster.start.side_effect = RuntimeError('AccessDeniedException password=private-secret token=dkuaps-private-key')
        with tempfile.TemporaryDirectory() as root:
            log = RunLog(Path(root), ['--attach-cluster', 'registered-id'])
            try:
                result = attach_cluster(self.client, 'registered-id', log)
            finally:
                log.close()
            persisted = log.path.read_text()
        self.assertEqual(result['warning']['code'], 'aws_access_denied')
        self.assertIn('cluster_attach_warning', persisted)
        self.assertNotIn('private-secret', persisted)
        self.assertNotIn('dkuaps-private-key', persisted)
        self.assertIn('frames', persisted)

    def test_interrupt_after_request_is_uncertain_and_does_not_retry(self):
        self.cluster.start.side_effect = KeyboardInterrupt()
        result = self.attempt()
        self.assertEqual(result['status'], 'attach_uncertain')
        self.assertEqual(result['warning']['code'], 'interrupted')
        self.cluster.start.assert_called_once()

    def test_timeout_is_uncertain_and_never_retried(self):
        self.cluster.start.side_effect = TimeoutError('private provider content')
        result = self.attempt()
        self.assertEqual(result['status'], 'attach_uncertain')
        self.assertEqual(result['warning']['code'], 'timeout')
        self.cluster.start.assert_called_once()

    def test_http_server_failure_may_have_accepted_operation(self):
        error = RuntimeError('upstream error')
        error.response = SimpleNamespace(status_code=503)
        self.cluster.start.side_effect = error
        result = self.attempt()
        self.assertEqual(result['status'], 'attach_uncertain')
        self.assertEqual(result['warning']['http_status'], 503)

    def test_verification_failure_keeps_definition_and_reports_uncertainty(self):
        first = SimpleNamespace(get_raw=lambda: {'state': 'NONE'})
        self.cluster.get_status.side_effect = [first, RuntimeError('token=private')]
        self.assertEqual(self.attempt()['status'], 'attach_uncertain')
        self.cluster.start.assert_called_once()

    def test_starting_after_request_is_not_claimed_as_attached(self):
        self.set_states('NONE', 'STARTING')
        result = self.attempt()
        self.assertEqual(result['status'], 'attach_in_progress')
        self.assertEqual(result['warning']['code'], 'verification_pending')
        self.cluster.start.assert_called_once()

    def test_nonrunning_after_request_is_uncertain(self):
        self.set_states('NONE', 'NONE')
        self.assertEqual(self.attempt()['status'], 'attach_uncertain')

    def test_preflight_error_never_sends_start(self):
        self.cluster.get_settings.side_effect = RuntimeError('Forbidden token=private')
        result = self.attempt()
        self.assertEqual(result['status'], 'attach_not_attempted')
        self.assertFalse(result['start_attach_performed'])
        self.cluster.start.assert_not_called()

    def test_invalid_id_rejected_before_lookups(self):
        for cluster_id in ('../cluster', '/path', 'name.json/path', 'name with spaces'):
            with self.subTest(cluster_id=cluster_id), self.assertRaises(ConfigureError):
                attach_cluster(self.client, cluster_id, self.log)
        self.client.get_cluster.assert_not_called()

    def test_missing_timeout_boundary_prevents_attach(self):
        self.client._session = None
        with self.assertRaisesRegex(ConfigureError, 'HTTP timeout'):
            attach_cluster(self.client, 'registered-id', self.log)
        self.cluster.start.assert_not_called()

    def test_request_timeout_applied_and_restored(self):
        with bounded_requests(self.client, 17):
            self.client._session.request('GET', 'http://fake')
        self.request.assert_called_once_with('GET', 'http://fake', timeout=17)
        self.assertIs(self.client._session.request, self.request)

    def test_cli_warning_exits_nonzero_after_temporary_key_cleanup(self):
        args = dss_configure.build_parser().parse_args(['--attach-cluster', 'registered-id'])
        self.cluster.start.side_effect = RuntimeError('NoCredentialsError: private error body')
        @contextmanager
        def fake_client(*unused):
            yield self.client
        output = io.StringIO()
        stderr = io.StringIO()
        with patch('dss_configure.cli.load_config', return_value=Config(Path('/unused'))), patch('dss_configure.cli.load_cluster') as load, patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temporary-id","key":"fake-key"}]', '']) as cli, redirect_stdout(output), redirect_stderr(stderr):
            self.assertEqual(dss_configure.run(args, self.log), 1)
        self.assertEqual(cli.call_args.args[1], ['api-key-delete', 'temporary-id'])
        load.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())['warning']['code'], 'aws_credentials_missing')
        self.assertIn('ERROR:', stderr.getvalue())
        self.assertNotIn('private error body', output.getvalue() + stderr.getvalue() + repr(self.log.record.call_args_list))

    def test_cli_attach_definition_resolves_registered_cluster_id(self):
        args = dss_configure.build_parser().parse_args(['--attach-cluster', 'my-eks'])
        body = {'name': 'Demo EKS', 'type': EKS_ATTACH_TYPE, 'architecture': 'KUBERNETES', 'params': {'config': {'clusterId': 'aws-eks'}}}
        self.client.list_clusters.return_value = [{'id': 'registered-id', 'name': 'Demo EKS'}]
        @contextmanager
        def fake_client(*unused):
            yield self.client
        output = io.StringIO()
        with patch('dss_configure.cli.load_config', return_value=Config(Path('/unused'))), patch('dss_configure.cli.cluster_path') as path, patch('dss_configure.cli.load_cluster', return_value=body) as load, patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temporary-id","key":"fake-key"}]', '']), redirect_stdout(output), redirect_stderr(io.StringIO()):
            path.return_value.exists.return_value = True
            path.return_value.is_symlink.return_value = False
            self.assertEqual(dss_configure.run(args, self.log), 0)
        load.assert_called_once()
        self.client.get_cluster.assert_called_once_with('registered-id')
        self.assertEqual(json.loads(output.getvalue())['cluster_id'], 'registered-id')

    def test_cli_missing_cluster_prints_registration_command(self):
        self.client.list_clusters.return_value = []

        @contextmanager
        def fake_client(*unused):
            yield self.client

        for selector, definition, expected in (
            ('nested/demo.json', {'name': 'Demo EKS'}, 'nested/demo.json'),
            ('missing-id', None, 'my-eks'),
        ):
            with self.subTest(selector=selector):
                args = dss_configure.build_parser().parse_args(['--attach-cluster', selector])
                stderr = io.StringIO()
                with patch('dss_configure.cli.load_config', return_value=Config(Path('/unused'))), patch('dss_configure.cli.cluster_path') as path, patch('dss_configure.cli.load_cluster', return_value=definition), patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temporary-id","key":"fake-key"}]', '']), redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                    path.return_value.exists.return_value = definition is not None
                    path.return_value.is_symlink.return_value = False
                    self.assertEqual(dss_configure.run(args, self.log), 1)
                self.assertIn('Cluster does not exist in DSS.', stderr.getvalue())
                self.assertIn('python3 dss_configure.py --add-cluster ' + expected, stderr.getvalue())
        self.client.get_cluster.assert_not_called()
        self.cluster.start.assert_not_called()

    def test_definition_lookup_requires_one_registered_match(self):
        body = {'name': 'Demo EKS'}
        for clusters in ([], [{'id': 'one', 'name': 'Demo EKS'}, {'id': 'two', 'name': 'Demo EKS'}], [{'name': ''}]):
            with self.subTest(clusters=clusters):
                self.client.list_clusters.return_value = clusters
                with self.assertRaises(ConfigureError):
                    cluster_id_from_definition(self.client, body)

    def test_attach_action_is_explicit_and_password_flags_are_refused(self):
        for argv in (['--attach-cluster', 'id', '--add-cluster', 'demo'], ['--attach-cluster', 'id', '--pass']):
            with self.subTest(argv=argv), patch('dss_configure.cli.RunLog') as log, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                dss_configure.main(argv)
            log.assert_not_called()


class DiagnosticTests(unittest.TestCase):
    def test_known_failures_get_actionable_reasons_without_raw_secrets(self):
        cases = [('AccessDeniedException', 'aws_access_denied'), ('ExpiredTokenException', 'aws_credentials_expired'),
                 ('NoCredentialsError', 'aws_credentials_missing'), ('InvalidClientTokenId', 'aws_credentials_invalid'),
                 ('ResourceNotFoundException', 'eks_cluster_not_found'), ('Forbidden', 'kubernetes_authentication'),
                 ('CERTIFICATE_VERIFY_FAILED', 'tls_trust'), ('NameResolutionError', 'dns_resolution'),
                 ('Connection refused', 'network_connection'), ('command not found: kubectl', 'missing_local_tool'),
                 ('InvalidParameterException', 'invalid_configuration'), ('unrecognized failure', 'unclassified_error')]
        for message, code in cases:
            with self.subTest(message=message):
                result = diagnose(RuntimeError(message + ' password=secret-value Authorization=private'))
                self.assertEqual(result['code'], code)
                self.assertNotIn('secret-value', json.dumps(result))
                self.assertNotIn('Authorization=private', json.dumps(result))
