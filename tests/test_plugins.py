"""Fake plugin SDK and temporary descriptor files; no installs or DSS calls."""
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
from dss_configure.tasks.plugins import install_plugins, load_install_list


class Future:
    def __init__(self, value=None, action=None):
        self.value = value
        self.action = action
    def wait_for_result(self):
        if self.action:
            self.action()
        return deepcopy(self.value)


class Settings:
    def __init__(self, plugin):
        self.plugin = plugin
        self.raw = deepcopy(plugin.raw)
    def get_raw(self):
        return self.raw
    def set_code_env(self, name):
        self.raw['codeEnvName'] = name
    def save(self):
        self.plugin.saves += 1
        self.plugin.raw = deepcopy(self.raw)


class Plugin:
    def __init__(self, plugin_id):
        self.plugin_id = plugin_id
        self.raw = {'presets': [{'password': 'private-value'}], 'permissions': [{'group': 'keep'}], 'custom': True}
        self.saves = 0
        self.create_calls = []
        self.create_error = None
        self.creation = {'envName': 'env-' + plugin_id}
        self.concurrent_binding = None
    def get_settings(self):
        return Settings(self)
    def create_code_env(self, **kwargs):
        self.create_calls.append(kwargs)
        if self.create_error:
            raise self.create_error
        def complete():
            if self.concurrent_binding:
                self.raw['codeEnvName'] = self.concurrent_binding
        return Future(self.creation, complete)


class Client:
    def __init__(self):
        self.items = {}
        self.plugins = {}
        self.install_calls = []
        self.install_errors = {}
        self.install_metadata = {}
        self.omit_install_readback = False
    def list_plugins(self):
        return list(self.items.values())
    def get_plugin(self, plugin_id):
        return self.plugins.setdefault(plugin_id, Plugin(plugin_id))
    def install_plugin_from_store(self, plugin_id):
        self.install_calls.append(plugin_id)
        if plugin_id in self.install_errors:
            raise self.install_errors[plugin_id]
        def complete():
            if not self.omit_install_readback:
                self.items[plugin_id] = {'id': plugin_id}
        return Future(self.install_metadata.get(plugin_id), complete)


class PluginTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.config = Config(self.root)
        self.client = Client()
        self.log = MagicMock()

    def plugin_files(self, plugin_id, spec=None, language='python', dev=False):
        root = self.root / 'plugins' / ('dev' if dev else 'installed') / plugin_id
        root.mkdir(parents=True)
        if spec is not None:
            path = root / 'code-env' / language
            path.mkdir(parents=True)
            (path / 'desc.json').write_text(json.dumps(spec))
        return root

    def existing(self, plugin_id, **metadata):
        self.client.items[plugin_id] = {'id': plugin_id, **metadata}
        return self.client.get_plugin(plugin_id)

    def run_install(self, ids):
        result = install_plugins(self.client, self.config, ids, self.log)
        self.assertNotIn('private-value', json.dumps(result) + repr(self.log.record.call_args_list))
        return result

    def test_installs_missing_plugin_creates_and_assigns_env_preserving_settings(self):
        self.client.install_metadata['agent-hub'] = {'pluginDesc': {'codeEnvSpec': {'conda': False}}}
        original = deepcopy(self.client.get_plugin('agent-hub').raw)
        result = self.run_install(['agent-hub'])
        item = result['plugins'][0]
        plugin = self.client.get_plugin('agent-hub')
        self.assertEqual(result['failed'], 0)
        self.assertEqual(item['installation'], 'installed')
        self.assertEqual(item['code_environment'], {'status': 'created', 'name': 'env-agent-hub'})
        self.assertEqual(plugin.raw, {**original, 'codeEnvName': 'env-agent-hub'})
        self.assertEqual(plugin.create_calls, [{'conda': False}])
        self.assertEqual(plugin.saves, 1)
        backup = Path(item['settings_backup'])
        self.assertEqual(json.loads(backup.read_text()), original)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_successful_repeat_does_not_reinstall_or_rebuild(self):
        self.client.install_metadata['agent-hub'] = {'pluginDesc': {'codeEnvSpec': {}}}
        self.run_install(['agent-hub'])
        result = self.run_install(['agent-hub'])
        self.assertEqual(self.client.install_calls, ['agent-hub'])
        plugin = self.client.get_plugin('agent-hub')
        self.assertEqual(len(plugin.create_calls), 1)
        self.assertEqual(plugin.saves, 1)
        self.assertEqual(result['plugins'][0]['code_environment']['status'], 'already_configured')

    def test_existing_plugin_missing_env_is_repaired_without_reinstall(self):
        plugin = self.existing('eks-clusters')
        self.plugin_files('eks-clusters', {'acceptedPythonInterpreters': ['PYTHON311']})
        result = self.run_install(['eks-clusters'])
        self.assertEqual(result['failed'], 0)
        self.assertFalse(self.client.install_calls)
        self.assertEqual(plugin.create_calls, [{'conda': False}])  # Plugin chooses its interpreter.
        self.assertEqual(plugin.raw['codeEnvName'], 'env-eks-clusters')

    def test_existing_assignment_is_preserved_without_other_settings_writes(self):
        plugin = self.existing('agent-hub')
        plugin.raw['codeEnvName'] = 'customer-selected-env'
        original = deepcopy(plugin.raw)
        result = self.run_install(['agent-hub'])
        self.assertEqual(result['plugins'][0]['code_environment']['name'], 'customer-selected-env')
        self.assertEqual(plugin.raw, original)
        self.assertFalse(plugin.create_calls)
        self.assertEqual(plugin.saves, 0)

    def test_plugin_without_env_spec_needs_no_creation_or_save(self):
        plugin = self.existing('plain-plugin')
        self.plugin_files('plain-plugin')
        self.assertEqual(self.run_install(['plain-plugin'])['plugins'][0]['code_environment']['status'], 'not_required')
        self.assertFalse(plugin.create_calls)
        self.assertEqual(plugin.saves, 0)

    def test_null_metadata_falls_back_to_files_instead_of_missing_a_required_env(self):
        self.existing('plugin', codeEnvSpec=None)
        self.plugin_files('plugin', {})
        self.assertEqual(self.run_install(['plugin'])['failed'], 0)
        self.assertEqual(len(self.client.get_plugin('plugin').create_calls), 1)

    def test_conda_and_r_descriptor_are_respected(self):
        plugin = self.existing('r-plugin', isDev=True)
        self.plugin_files('r-plugin', {'conda': True}, language='R', dev=True)
        self.assertEqual(self.run_install(['r-plugin'])['failed'], 0)
        self.assertEqual(plugin.create_calls, [{'conda': True}])

    def test_local_descriptor_options_win_over_incomplete_api_metadata(self):
        plugin = self.existing('plugin', codeEnvSpec={})
        self.plugin_files('plugin', {'conda': True})
        self.assertEqual(self.run_install(['plugin'])['failed'], 0)
        self.assertEqual(plugin.create_calls, [{'conda': True}])

    def test_server_already_assigned_created_env_needs_no_settings_save(self):
        plugin = self.existing('plugin', codeEnvSpec={})
        plugin.concurrent_binding = 'env-plugin'
        self.assertEqual(self.run_install(['plugin'])['failed'], 0)
        self.assertEqual(plugin.raw['codeEnvName'], 'env-plugin')
        self.assertEqual(plugin.saves, 0)

    def test_assignment_readback_failure_is_not_reported_as_ready(self):
        plugin = self.existing('plugin', codeEnvSpec={})
        def wrong_assignment(settings):
            settings.plugin.raw['codeEnvName'] = 'unexpected-env'
        with patch.object(Settings, 'save', autospec=True, side_effect=wrong_assignment):
            result = self.run_install(['plugin'])
        self.assertEqual(result['failed'], 1)
        self.assertIn('read-back failed', result['plugins'][0]['diagnostic']['reason'])
        self.assertEqual(plugin.raw['presets'], [{'password': 'private-value'}])

    def test_missing_local_files_is_failure_not_silently_no_env_required(self):
        self.existing('plugin')
        result = self.run_install(['plugin'])
        self.assertEqual(result['failed'], 1)
        self.assertFalse(self.client.get_plugin('plugin').create_calls)
        self.assertIn('Cannot inspect', result['plugins'][0]['diagnostic']['reason'])

    def test_build_failure_preserves_plugin_and_continues_other_items(self):
        first = self.existing('broken', codeEnvSpec={})
        first.create_error = RuntimeError('No matching distribution found token=private-value')
        self.existing('plain')
        self.plugin_files('plain')
        result = self.run_install(['broken', 'plain'])
        self.assertEqual(result['status'], 'completed_with_errors')
        self.assertEqual(result['failed'], 1)
        self.assertEqual(result['plugins'][1]['status'], 'ready')
        self.assertEqual(first.saves, 0)
        self.assertNotIn('codeEnvName', first.raw)

    def test_install_failure_does_not_retry_and_continues_other_items(self):
        self.client.install_errors['missing'] = RuntimeError('store failure with private-value')
        self.existing('plain')
        self.plugin_files('plain')
        result = self.run_install(['missing', 'plain'])
        self.assertEqual(result['failed'], 1)
        self.assertEqual(self.client.install_calls, ['missing'])
        self.assertEqual(result['plugins'][0]['installation'], 'not_confirmed')
        self.assertEqual(result['plugins'][1]['status'], 'ready')

    def test_install_readback_missing_does_not_create_environment(self):
        self.client.omit_install_readback = True
        result = self.run_install(['missing'])
        self.assertEqual(result['failed'], 1)
        self.assertNotIn('missing', self.client.plugins)

    def test_missing_env_name_is_failure_without_assignment(self):
        plugin = self.existing('plugin', codeEnvSpec={})
        plugin.creation = {}
        self.assertEqual(self.run_install(['plugin'])['failed'], 1)
        self.assertEqual(plugin.saves, 0)

    def test_task_result_error_is_not_reported_as_success(self):
        plugin = self.existing('plugin', codeEnvSpec={})
        plugin.creation = {'envName': 'partial-env', 'messages': {'error': True, 'messages': ['private-value']}}
        self.assertEqual(self.run_install(['plugin'])['failed'], 1)
        self.assertEqual(plugin.saves, 0)

    def test_concurrent_assignment_preserved_without_overwriting_or_deleting(self):
        plugin = self.existing('plugin', codeEnvSpec={})
        plugin.concurrent_binding = 'gui-selected-env'
        result = self.run_install(['plugin'])
        self.assertEqual(result['failed'], 1)
        self.assertEqual(plugin.raw['codeEnvName'], 'gui-selected-env')
        self.assertEqual(result['plugins'][0]['created_code_environment'], 'env-plugin')
        self.assertEqual(plugin.saves, 0)

    def test_initial_list_failure_prevents_any_installs(self):
        with patch.object(self.client, 'list_plugins', side_effect=RuntimeError('permission denied')):
            with self.assertRaises(RuntimeError):
                self.run_install(['plugin'])
        self.assertFalse(self.client.install_calls)

    def test_list_schema_deduplicates_ids_and_accepts_empty_list(self):
        path = self.root / 'install_list.json'
        path.write_text('["agent-hub", "eks-clusters", "agent-hub"]')
        self.assertEqual(load_install_list(self.root), ['agent-hub', 'eks-clusters'])
        path.write_text('[]')
        self.assertEqual(load_install_list(self.root), [])
        for value in ({'plugins': ['agent-hub']}, ['../escape'], [123], ['https://example.org/plugin'], [' agent-hub ']):
            path.write_text(json.dumps(value))
            with self.assertRaises(ConfigureError):
                load_install_list(self.root)

    def test_cli_partial_failure_exits_nonzero_after_key_cleanup(self):
        args = dss_configure.build_parser().parse_args(['--install-plugins'])
        self.client.install_errors['plugin'] = RuntimeError('private-value')
        @contextmanager
        def fake_client(*unused):
            yield self.client
        output = io.StringIO()
        stderr = io.StringIO()
        with patch('dss_configure.cli.load_config', return_value=self.config), patch('dss_configure.cli.load_install_list', return_value=['plugin']), patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temp-id","key":"fake-key"}]', '']) as cli, redirect_stdout(output), redirect_stderr(stderr):
            self.assertEqual(dss_configure.run(args, self.log), 1)
        self.assertEqual(cli.call_args.args[1], ['api-key-delete', 'temp-id'])
        self.assertEqual(json.loads(output.getvalue())['failed'], 1)
        self.assertNotIn('private-value', output.getvalue() + stderr.getvalue())

    def test_empty_list_does_not_bootstrap_or_create_key(self):
        args = dss_configure.build_parser().parse_args(['--install-plugins'])
        with patch('dss_configure.cli.load_config', return_value=self.config), patch('dss_configure.cli.load_install_list', return_value=[]), patch('dss_configure.cli.bootstrap') as bootstrap, patch('dss_configure.cli.temporary_admin_key') as key, redirect_stdout(io.StringIO()):
            self.assertEqual(dss_configure.run(args, self.log), 0)
        bootstrap.assert_not_called()
        key.assert_not_called()

    def test_password_options_and_other_actions_are_rejected(self):
        for argv in (['--install-plugins', '--pass'], ['--install-plugins', '--test']):
            with patch('dss_configure.cli.RunLog') as log, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                dss_configure.main(argv)
            log.assert_not_called()
