"""Offline registration tests; no DSS/AWS calls or cluster lifecycle actions."""
from tests import ROOT
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from dss_configure import cli as dss_configure
from dss_configure.lib.config import Config, ConfigureError
from dss_configure.tasks.clusters import add_cluster, load_cluster, cluster_path

EXAMPLE = ROOT / 'examples/clusters/example-eks.json'


class ClusterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.body = json.loads(EXAMPLE.read_text())
        self.path = self.root / 'demo.json'
        self.path.write_text(json.dumps(self.body))
        self.client = MagicMock(spec=['list_plugins', 'list_clusters', 'create_cluster', 'get_cluster'])
        self.client.list_plugins.return_value = [{'id': 'eks-clusters'}]
        self.client.list_clusters.return_value = []
        self.cluster = MagicMock(spec=['cluster_id', 'get_settings', 'get_status', 'start', 'stop', 'delete'])
        self.cluster.cluster_id = 'server-generated-id'
        self.cluster.get_settings.return_value.get_raw.return_value = deepcopy(self.body)
        self.client.create_cluster.return_value = self.cluster

    def test_create_uses_sdk_architecture_and_returned_identifier_without_starting(self):
        result = add_cluster(self.client, load_cluster('demo', self.root))
        self.client.create_cluster.assert_called_once_with(cluster_name=self.body['name'], cluster_type=self.body['type'],
                                                          params=self.body['params'], cluster_architecture='KUBERNETES')
        self.assertEqual(result['status'], 'registered')
        self.assertEqual(result['cluster_id'], 'server-generated-id')
        self.assertFalse(result['start_attach_performed'])
        self.assertNotIn('params', result)
        for method in (self.cluster.start, self.cluster.stop, self.cluster.delete):
            method.assert_not_called()

    def test_existing_name_or_identifier_reports_state_before_create(self):
        for item in ({'id': 'different-id', 'name': self.body['name']}, {'id': self.body['name'], 'name': 'different-name'}):
            with self.subTest(item=item):
                self.client.list_clusters.return_value = [item]
                self.cluster.get_status.return_value.get_raw.return_value = {'state': 'NONE'}
                self.client.get_cluster.return_value = self.cluster
                result = add_cluster(self.client, self.body)
                self.assertEqual(result['status'], 'already_exists')
                self.assertEqual(result['cluster_id'], item['id'])
                self.assertEqual(result['state'], 'NONE')
                self.cluster.start.assert_not_called()
                self.client.create_cluster.assert_not_called()

    def test_unrelated_existing_cluster_does_not_prevent_registration(self):
        self.client.list_clusters.return_value = [{'id': 'another-id', 'name': 'another-name'}]
        self.assertEqual(add_cluster(self.client, self.body)['status'], 'registered')

    def test_missing_plugin_refused_without_installing_or_creating(self):
        self.client.list_plugins.return_value = []
        with self.assertRaisesRegex(ConfigureError, 'must already be installed'):
            add_cluster(self.client, self.body)
        self.client.list_clusters.assert_called_once()
        self.client.create_cluster.assert_not_called()

    def test_list_failure_is_never_interpreted_as_absence(self):
        for method in ('list_plugins', 'list_clusters'):
            with self.subTest(method=method):
                mock = getattr(self.client, method)
                mock.side_effect = RuntimeError('permission/connectivity error')
                with self.assertRaises(RuntimeError):
                    add_cluster(self.client, self.body)
                self.client.create_cluster.assert_not_called()
                mock.side_effect = None

    def test_malformed_list_fails_closed(self):
        for plugins, clusters in [({}, []), ([{}], []), ([{'id': 'eks-clusters'}], {}), ([{'id': 'eks-clusters'}], [{}])]:
            with self.subTest(plugins=plugins, clusters=clusters):
                self.client.list_plugins.return_value = plugins
                self.client.list_clusters.return_value = clusters
                with self.assertRaises(ConfigureError):
                    add_cluster(self.client, self.body)
                self.client.create_cluster.assert_not_called()

    def test_uncertain_create_not_retried_and_secret_details_suppressed(self):
        self.client.create_cluster.side_effect = RuntimeError('credential-in-response')
        with self.assertRaisesRegex(ConfigureError, 'uncertain') as error:
            add_cluster(self.client, self.body)
        self.assertNotIn('credential-in-response', str(error.exception))
        self.client.create_cluster.assert_called_once()
        self.cluster.delete.assert_not_called()
        self.cluster.start.assert_not_called()

    def test_readback_failure_not_deleted_retried_or_started(self):
        self.cluster.get_settings.side_effect = RuntimeError('sensitive response')
        with self.assertRaisesRegex(ConfigureError, 'read-back failed') as error:
            add_cluster(self.client, self.body)
        self.assertNotIn('sensitive response', str(error.exception))
        self.client.create_cluster.assert_called_once()
        self.cluster.delete.assert_not_called()
        self.cluster.start.assert_not_called()

    def test_wrong_readback_target_is_not_reported_as_success(self):
        saved = deepcopy(self.body)
        saved['params']['config']['clusterId'] = 'different-aws-cluster'
        self.cluster.get_settings.return_value.get_raw.return_value = saved
        with self.assertRaisesRegex(ConfigureError, 'read-back failed'):
            add_cluster(self.client, self.body)

    def test_server_defaults_allowed_in_readback(self):
        saved = deepcopy(self.body)
        saved['id'] = 'server-generated-id'
        saved['params']['config']['serverDefault'] = True
        self.cluster.get_settings.return_value.get_raw.return_value = saved
        self.assertEqual(add_cluster(self.client, self.body)['status'], 'registered')

    def test_selector_supports_private_local_files_and_rejects_escape(self):
        (self.root / 'local').mkdir()
        (self.root / 'local/private.json').write_text(json.dumps(self.body))
        self.assertEqual(load_cluster('local/private.json', self.root), self.body)
        for selector in ('../outside', '/absolute/path', 'local/../../outside', 'nested/demo'):
            with self.subTest(selector=selector), self.assertRaises(ConfigureError):
                cluster_path(selector, self.root)
        with tempfile.TemporaryDirectory() as elsewhere:
            (self.root / 'outside.json').symlink_to(Path(elsewhere) / 'file.json')
            with self.assertRaises(ConfigureError):
                cluster_path('outside', self.root)

    def test_schema_rejects_unsupported_architecture_type_and_metadata(self):
        for change in ({'architecture': 'HADOOP'}, {'type': 'pycluster_eks-clusters_create-eks-cluster'}, {'id': 'exported-id'}, {'name': ''}, {'params': []}):
            with self.subTest(change=change):
                self.path.write_text(json.dumps({**self.body, **change}))
                with self.assertRaises(ConfigureError):
                    load_cluster('demo', self.root)

    def test_required_aws_target_and_inline_region_are_validated(self):
        for config in ({}, {'clusterId': ''}, {'clusterId': 'aws-cluster', 'connectionInfo': {'mode': 'INLINE', 'inlinedConfig': {}}}):
            with self.subTest(config=config):
                self.path.write_text(json.dumps({**self.body, 'params': {'config': config}}))
                with self.assertRaises(ConfigureError):
                    load_cluster('demo', self.root)

    def test_cli_cleans_temporary_key_after_registration_failure(self):
        args = dss_configure.build_parser().parse_args(['--add-cluster', 'demo'])
        config = Config(Path('/unused'))
        @contextmanager
        def fake_client(*unused):
            yield self.client
        self.client.create_cluster.side_effect = RuntimeError('private error body')
        with patch('dss_configure.cli.load_config', return_value=config), patch('dss_configure.cli.load_cluster', return_value=self.body), patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temporary-id","key":"fake-key"}]', '']) as cli, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(dss_configure.run(args, MagicMock()), 1)
        self.assertEqual(cli.call_args.args[1], ['api-key-delete', 'temporary-id'])
        self.cluster.start.assert_not_called()

    def test_invalid_definition_fails_before_key_creation(self):
        args = dss_configure.build_parser().parse_args(['--add-cluster', 'missing'])
        with patch('dss_configure.cli.load_config', return_value=Config(Path('/unused'))), patch('dss_configure.cli.load_cluster', side_effect=ConfigureError('invalid definition')), patch('dss_configure.cli.temporary_admin_key') as key, patch('dss_configure.cli.bootstrap') as bootstrap, redirect_stderr(io.StringIO()):
            self.assertEqual(dss_configure.run(args, MagicMock()), 1)
        key.assert_not_called()
        bootstrap.assert_not_called()

    def test_cluster_action_excludes_password_options_and_other_actions(self):
        for argv in (['--add-cluster', 'demo', '--pass'], ['--add-cluster', 'demo', '--get-pass', 'PASSWORD'], ['--add-cluster', 'demo', '--test']):
            with self.subTest(argv=argv), patch('dss_configure.cli.RunLog') as log, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                dss_configure.main(argv)
            log.assert_not_called()
