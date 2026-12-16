"""Registration succeeds even when the subsequent guarded attachment warns."""
from tests import ROOT
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from dss_configure import cli as dss_configure
from dss_configure.lib.config import Config, ConfigureError
from dss_configure.tasks.clusters import register_and_attach


class AutoAttachTests(unittest.TestCase):
    def setUp(self):
        self.body = json.loads((ROOT / 'examples/clusters/example-eks.json').read_text())
        self.client = MagicMock(spec=['_session', 'list_plugins', 'list_clusters', 'create_cluster', 'get_cluster'])
        self.client._session = SimpleNamespace(request=MagicMock())
        self.client.list_plugins.return_value = [{'id': 'eks-clusters'}]
        self.client.list_clusters.return_value = []
        self.cluster = MagicMock(spec=['cluster_id', 'get_settings', 'get_status', 'start', 'delete', 'stop'])
        self.cluster.cluster_id = 'returned-dss-id'
        self.cluster.get_settings.return_value.get_raw.return_value = deepcopy(self.body)
        self.set_states('NONE', 'RUNNING')
        self.client.create_cluster.return_value = self.cluster
        self.client.get_cluster.return_value = self.cluster
        self.log = MagicMock()

    def set_states(self, *states):
        self.cluster.get_status.side_effect = [SimpleNamespace(get_raw=lambda state=state: {'state': state}) for state in states]

    def test_registration_then_attach_uses_returned_id_once(self):
        result = register_and_attach(self.client, self.body, self.log)
        self.assertEqual(result['status'], 'registered')
        self.assertEqual(result['attachment']['status'], 'attached')
        self.assertTrue(result['start_attach_performed'])
        self.client.create_cluster.assert_called_once()
        self.client.get_cluster.assert_called_once_with('returned-dss-id')
        self.cluster.start.assert_called_once()
        self.cluster.delete.assert_not_called()
        self.cluster.stop.assert_not_called()

    def test_failed_attach_retains_registered_result_and_diagnostic(self):
        self.cluster.start.side_effect = RuntimeError('ResourceNotFoundException password=private-value')
        result = register_and_attach(self.client, self.body, self.log)
        self.assertEqual(result['status'], 'registered')
        self.assertEqual(result['attachment']['status'], 'attach_failed')
        self.assertEqual(result['warning']['code'], 'eks_cluster_not_found')
        self.assertNotIn('private-value', json.dumps(result) + repr(self.log.record.call_args_list))
        self.cluster.start.assert_called_once()
        self.cluster.delete.assert_not_called()
        self.cluster.get_settings.return_value.save.assert_not_called()

    def test_timeout_after_registration_warns_without_retry(self):
        self.cluster.start.side_effect = TimeoutError('private provider data')
        result = register_and_attach(self.client, self.body, self.log)
        self.assertEqual(result['status'], 'registered')
        self.assertEqual(result['attachment']['status'], 'attach_uncertain')
        self.cluster.start.assert_called_once()
        self.client.create_cluster.assert_called_once()

    def test_attach_preparation_failure_does_not_lose_registration(self):
        self.client._session = None
        result = register_and_attach(self.client, self.body, self.log)
        self.assertEqual(result['status'], 'registered')
        self.assertEqual(result['warning']['code'], 'attachment_preparation_failed')
        self.assertFalse(result['start_attach_performed'])
        self.cluster.start.assert_not_called()

    def test_no_attach_if_existing_definition_found(self):
        self.client.list_clusters.return_value = [{'id': 'existing', 'name': self.body['name']}]
        result = register_and_attach(self.client, self.body, self.log)
        self.assertEqual(result['status'], 'already_exists')
        self.assertEqual(result['state'], 'NONE')
        self.client.create_cluster.assert_not_called()
        self.client.get_cluster.assert_called_once_with('existing')
        self.cluster.start.assert_not_called()

    def test_no_attach_if_registration_readback_fails(self):
        self.cluster.get_settings.side_effect = RuntimeError('unreadable registration')
        with self.assertRaises(ConfigureError):
            register_and_attach(self.client, self.body, self.log)
        self.client.get_cluster.assert_not_called()
        self.cluster.start.assert_not_called()

    def test_cli_attach_failure_is_warning_exit_zero_after_key_cleanup(self):
        self.cluster.start.side_effect = RuntimeError('NoCredentialsError: private-value')
        args = dss_configure.build_parser().parse_args(['--add-cluster', 'my-eks'])
        @contextmanager
        def fake_client(*unused):
            yield self.client
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch('dss_configure.cli.load_config', return_value=Config(Path('/unused'))), patch('dss_configure.cli.load_cluster', return_value=self.body), patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temp-id","key":"fake-key"}]', '']) as cli, redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(dss_configure.run(args, self.log), 0)
        self.assertEqual(cli.call_args.args[1], ['api-key-delete', 'temp-id'])
        result = json.loads(stdout.getvalue())
        self.assertEqual(result['status'], 'registered')
        self.assertEqual(result['attachment']['status'], 'attach_failed')
        self.assertIn('WARNING:', stderr.getvalue())
        self.assertNotIn('private-value', stdout.getvalue() + stderr.getvalue())

    def test_key_cleanup_failure_still_returns_nonzero(self):
        args = dss_configure.build_parser().parse_args(['--add-cluster', 'my-eks'])
        @contextmanager
        def fake_client(*unused):
            yield self.client
        with patch('dss_configure.cli.load_config', return_value=Config(Path('/unused'))), patch('dss_configure.cli.load_cluster', return_value=self.body), patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temp-id","key":"fake-key"}]', ConfigureError('cleanup failed')]), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(dss_configure.run(args, self.log), 1)
