"""Offline runtime JSON merges, API persistence, examples, and key cleanup."""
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
from dss_configure.tasks.runtime_configs import load_runtime_definitions, merge_runtime, configure_runtime, configure_spark



class FakeClient:
    def __init__(self, raw=None):
        self.raw = deepcopy(raw or {})
        self.saves = 0
        self.reads = 0
        self.fail_save = False
        self.bad_readback = False
        self.concurrent = False

    def get_general_settings(self):
        self.reads += 1
        if self.concurrent and self.reads == 2:
            self.raw['containerSettings']['cdeEnabled'] = True
        owner = self
        class Settings:
            def __init__(self):
                self.raw = deepcopy(owner.raw)
            def get_raw(self):
                return self.raw
            def save(self):
                owner.saves += 1
                if owner.fail_save:
                    raise RuntimeError('private-credential')
                owner.raw = deepcopy(self.raw)
                if owner.bad_readback:
                    owner.raw['containerSettings']['executionConfigs'] = []
        return Settings()


class RuntimeConfigTests(unittest.TestCase):
    def setUp(self):
        self.bundle = load_runtime_definitions('containers', ROOT / 'examples/containers')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Config(Path(self.temp.name))
        self.log = MagicMock()

    def test_examples_have_requested_names_and_resource_values(self):
        result = merge_runtime({}, self.bundle, 'containers')
        self.assertEqual(result['buildConfigs'][0]['name'], 'default-image-build')
        self.assertEqual(result['buildConfigs'][0]['dockerBuilderConfig']['pushConfigs'][0]['repositoryURL'], '000000000000.dkr.ecr.us-west-2.amazonaws.com')
        configs = {entry['name']: entry for entry in result['executionConfigs']}
        self.assertEqual(set(configs), {'k8s-gpu', 'k8s-nongpu'})
        for execution in configs.values():
            self.assertEqual(execution['imageBuildConfig'], 'default-image-build')
            runtime = execution['kubernetesRuntimeConfig']
            self.assertEqual(runtime['kubernetesNamespace'], 'dssns-${dssUserLogin}')
            self.assertTrue(runtime['ensureNamespaceCompliance'])
            self.assertTrue(runtime['createNamespace'])
            self.assertEqual(runtime['nodeSelector'], '')
            self.assertEqual({key: runtime['kubernetesResources'][key] for key in ('memRequestMB', 'memLimitMB', 'cpuRequest', 'cpuLimit')}, {'memRequestMB':2000, 'memLimitMB':2000, 'cpuRequest':0.5, 'cpuLimit':2})
        self.assertEqual(configs['k8s-gpu']['kubernetesRuntimeConfig']['kubernetesResources']['customLimits'][0]['key'], 'nvidia.com/gpu')
        self.assertEqual(configs['k8s-gpu']['kubernetesRuntimeConfig']['kubernetesResources']['customLimits'][0]['value'], '1')

    def test_spark_example_settings_and_selector_documentation(self):
        bundle = load_runtime_definitions('spark', ROOT / 'examples/spark')
        result = merge_runtime({}, bundle, 'spark')
        execution = result['executionConfigs'][0]
        self.assertEqual(execution['name'], 'k8s-spark')
        self.assertEqual(execution['imageBuildConfig'], 'default-image-build')
        props = {p['key']:p['value'] for p in execution['conf']}
        self.assertEqual(props['spark.executor.memory'], '3g')
        self.assertEqual(props['spark.sql.shuffle.partitions'], '40')
        self.assertEqual(props['spark.kubernetes.memoryOverheadFactor'], '0.99')
        self.assertEqual(props['spark.port.maxRetries'], '200')
        self.assertNotIn('spark.kubernetes.node.selector.workerType', props)
        self.assertEqual(execution['kubernetesSettings']['managedNamespace'], 'dssns-${dssUserLogin}')
        self.assertEqual(execution['kubernetesSettings']['authenticationMode'], 'DYNAMIC_SERVICE_ACCOUNT')

    def test_merge_preserves_other_names_fields_and_keyed_properties(self):
        current = merge_runtime({}, self.bundle, 'containers')
        current['customSetting'] = {'password': 'private-credential'}
        current['executionConfigs'].append({'name': 'existing-other', 'custom': True})
        entry = current['executionConfigs'][0]
        entry['siteSetting'] = True
        entry['properties'] = [{'key':'site.custom', 'value':'keep'}]
        entry['kubernetesRuntimeConfig']['nodeSelector'] = 'old-selector'
        current['buildConfigs'][0]['siteBuildSetting'] = 'keep'
        changed = merge_runtime(current, self.bundle, 'containers')
        self.assertEqual(changed['customSetting'], current['customSetting'])
        self.assertEqual(changed['executionConfigs'][-1]['name'], 'existing-other')
        self.assertTrue(changed['executionConfigs'][0]['siteSetting'])
        self.assertEqual(changed['executionConfigs'][0]['properties'], entry['properties'])
        self.assertEqual(changed['executionConfigs'][0]['kubernetesRuntimeConfig']['nodeSelector'], '')
        self.assertEqual(changed['buildConfigs'][0]['siteBuildSetting'], 'keep')
        self.assertEqual(entry['kubernetesRuntimeConfig']['nodeSelector'], 'old-selector')

    def test_named_spark_properties_update_without_erasing_other_keys(self):
        bundle = load_runtime_definitions('spark', ROOT / 'examples/spark')
        current = merge_runtime({}, bundle, 'spark')
        current['executionConfigs'][0]['conf'].append({'key':'site.custom', 'value':'private-credential', 'secret':True})
        bundle['executionConfigs'][0]['conf'][0]['value'] = '4g'
        result = merge_runtime(current, bundle, 'spark')
        props = {p['key']:p['value'] for p in result['executionConfigs'][0]['conf']}
        self.assertEqual(props['spark.executor.memory'], '4g')
        self.assertEqual(props['site.custom'], 'private-credential')

    def test_missing_build_reference_refused(self):
        self.bundle['executionConfigs'][0]['imageBuildConfig'] = 'missing'
        with self.assertRaisesRegex(ConfigureError, 'imageBuildConfig'):
            merge_runtime({}, self.bundle, 'containers')

    def test_existing_build_reference_can_be_used_without_local_build_file(self):
        current = {'buildConfigs':deepcopy(self.bundle['buildConfigs'])}
        self.bundle['buildConfigs'] = []
        self.assertEqual(len(merge_runtime(current, self.bundle, 'containers')['executionConfigs']), 2)

    def test_wrong_domain_base_type_and_missing_default_ref_refused(self):
        for error in ('base', 'default'):
            bundle = deepcopy(self.bundle)
            if error == 'base':
                bundle['buildConfigs'][0]['baseImageType'] = 'SPARK'
            else:
                bundle['settings']['defaultExecutionConfig'] = 'missing'
            with self.assertRaises(ConfigureError):
                merge_runtime({}, bundle, 'containers')

    def test_api_save_preserves_other_sections_and_creates_private_backup(self):
        client = FakeClient({'containerSettings': {'cdeEnabled':False}, 'security':{'site':'keep'}, 'sparkSettings':{'custom':'keep'}})
        result = configure_runtime(client, self.config, 'containers', self.bundle, self.log)
        self.assertEqual(client.saves, 1)
        self.assertEqual(client.raw['security'], {'site':'keep'})
        self.assertEqual(client.raw['sparkSettings'], {'custom':'keep'})
        backup = Path(result['backup'])
        self.assertEqual(json.loads(backup.read_text()), {'cdeEnabled':False})
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(configure_runtime(client, self.config, 'containers', self.bundle, self.log)['status'], 'already_exists')
        self.assertEqual(client.saves, 1)
        self.assertEqual(len(list(backup.parent.glob('*.json'))), 1)

    def test_existing_container_config_skips_entire_apply(self):
        for section in (
            {'buildConfigs': [{'name': 'admin-build'}]},
            {'executionConfigs': [{'name': 'admin-execution'}]},
            {'defaultExecutionConfig': 'admin-execution'},
        ):
            with self.subTest(section=section):
                raw = {'containerSettings': {**section, 'cdeEnabled': True}}
                client = FakeClient(raw)
                result = configure_runtime(client, self.config, 'containers', self.bundle, self.log)
                self.assertEqual(result['status'], 'already_exists')
                self.assertEqual(client.raw, raw)
                self.assertEqual(client.saves, 0)
                self.assertEqual(list(Path(self.temp.name).rglob('*.json')), [])

    def test_concurrent_server_change_aborts_without_save(self):
        client = FakeClient({'containerSettings':{}})
        client.concurrent = True
        with self.assertRaisesRegex(ConfigureError, 'concurrently'):
            configure_runtime(client, self.config, 'containers', self.bundle, self.log)
        self.assertEqual(client.saves, 0)
        self.assertEqual(list(Path(self.temp.name).rglob('*.json')), [])

    def test_save_and_readback_failures_no_rollback_or_retry(self):
        for failure in ('fail_save', 'bad_readback'):
            with self.subTest(failure=failure):
                client = FakeClient()
                setattr(client, failure, True)
                with self.assertRaisesRegex(ConfigureError, 'uncertain') as error:
                    configure_runtime(client, self.config, 'containers', self.bundle, self.log)
                self.assertNotIn('private-credential', str(error.exception))
                self.assertEqual(client.saves, 1)

    def test_duplicate_names_across_files_rejected(self):
        root = Path(self.temp.name)
        (root/'build-configs').mkdir()
        for name in ('one','two'):
            (root/'build-configs'/f'{name}.json').write_text(json.dumps(self.bundle['buildConfigs'][0]))
        with self.assertRaisesRegex(ConfigureError, 'Duplicate'):
            load_runtime_definitions('containers', root)

    def test_invalid_files_and_missing_or_empty_directory_rejected(self):
        root = Path(self.temp.name)
        with self.assertRaises(ConfigureError):
            load_runtime_definitions('containers', root/'missing')
        with self.assertRaises(ConfigureError):
            load_runtime_definitions('containers', root)
        for value in ('{"buildConfigs":[]}', '[]', '{invalid}', '{"maximumConcurrentImageBuilds":true}'):
            (root/'settings.json').write_text(value)
            with self.assertRaises(ConfigureError):
                load_runtime_definitions('containers', root)

    def test_invalid_resources_property_types_and_nonfinite_numbers(self):
        root = Path(self.temp.name)
        (root/'execution-configs').mkdir()
        path = root/'execution-configs/test.json'
        for key, value in [('memRequestMB', 2.5), ('cpuLimit', True), ('cpuRequest', -2), ('memRequestMB', 5000), ('cpuRequest', float('nan'))]:
            body = deepcopy(self.bundle['executionConfigs'][0])
            body['kubernetesRuntimeConfig']['kubernetesResources'][key] = value
            path.write_text(json.dumps(body))
            with self.assertRaises(ConfigureError):
                load_runtime_definitions('containers', root)
        for field, value in [('nodeSelector', None), ('createNamespace', 'true')]:
            body = deepcopy(self.bundle['executionConfigs'][0])
            body['kubernetesRuntimeConfig'][field] = value
            path.write_text(json.dumps(body))
            with self.assertRaises(ConfigureError):
                load_runtime_definitions('containers', root)

    def test_escaped_symlinks_and_unknown_object_fields_rejected(self):
        root = Path(self.temp.name)/'root'
        root.mkdir()
        outside = Path(self.temp.name)/'outside'
        outside.mkdir()
        (root/'build-configs').symlink_to(outside)
        with self.assertRaises(ConfigureError):
            load_runtime_definitions('containers', root)
        (root/'build-configs').unlink()
        (root/'build-configs').mkdir()
        (root/'build-configs/test.json').symlink_to(outside/'file.json')
        (outside/'file.json').write_text('{}')
        with self.assertRaises(ConfigureError):
            load_runtime_definitions('containers', root)

    def test_host_changes_are_api_only_local_bundle_unchanged(self):
        bundle = load_runtime_definitions('spark', ROOT / 'examples/spark')
        before = deepcopy(bundle)
        from dss_configure.lib.driver_host import reconcile_driver_hosts
        def reconcile(executions, timeout):
            return reconcile_driver_hosts(executions, timeout, snapshot=lambda timeout: ({'10.2.3.4'}, '10.2.3.4'))
        client = FakeClient({'containerSettings':{'keep':True}})
        with patch('dss_configure.tasks.runtime_configs.reconcile_driver_hosts', side_effect=reconcile):
            result = configure_runtime(client, self.config, 'spark', bundle, self.log)
        self.assertEqual(bundle, before)
        props = {p['key']:p['value'] for p in client.raw['sparkSettings']['executionConfigs'][0]['conf']}
        self.assertEqual(props['spark.driver.host'], '10.2.3.4')
        self.assertEqual(props['spark.dku.driver.host'], '10.2.3.4')
        self.assertEqual(len(result['driver_hosts']), 2)
        self.assertEqual(client.raw['containerSettings'], {'keep':True})
        self.assertNotIn('10.2.3.4', repr(self.log.record.call_args_list))

    def test_existing_spark_only_refreshes_present_driver_host_properties(self):
        bundle = load_runtime_definitions('spark', ROOT / 'examples/spark')
        existing = {
            'sparkEnabled': False,
            'buildConfigs': [{'name': 'admin-build'}],
            'executionConfigs': [{'name': 'admin-spark', 'conf': [
                {'key': 'spark.driver.host', 'value': '10.2.3.5'},
                {'key': 'spark.executor.memory', 'value': '12g'},
            ]}],
        }
        client = FakeClient({'sparkSettings': existing})
        with patch('dss_configure.lib.driver_host.network_snapshot',
                   return_value=({'10.2.3.4'}, '10.2.3.4')):
            result = configure_runtime(client, self.config, 'spark', bundle, self.log)
            self.assertEqual(result['status'], 'configured')
            result = configure_runtime(client, self.config, 'spark', bundle, self.log)
            self.assertEqual(result['status'], 'already_exists')
        expected = deepcopy(existing)
        expected['executionConfigs'][0]['conf'][0]['value'] = '10.2.3.4'
        self.assertEqual(client.raw['sparkSettings'], expected)
        self.assertEqual(client.saves, 1)

    def test_spark_refreshes_env_site_and_dss_with_one_detected_ip(self):
        bundle = load_runtime_definitions('spark', ROOT / 'examples/spark')
        path = self.config.data_dir / 'bin' / 'env-site.sh'
        path.parent.mkdir()
        before = '# Site settings\nexport DKU_BACKEND_EXT_HOST=10.2.3.5 # Spark\nexport KEEP=site\n'
        path.write_text(before)
        path.chmod(0o750)
        client = FakeClient()
        with patch('dss_configure.tasks.runtime_configs.network_snapshot',
                   return_value=({'10.2.3.4'}, '10.2.3.4')) as snapshot:
            result = configure_spark(client, self.config, bundle, self.log)
            snapshot.assert_called_once_with(self.config.command_timeout)
            self.assertEqual(result['env_site'], 'updated')
            result = configure_spark(client, self.config, bundle, self.log)
            self.assertEqual(result['status'], 'already_exists')
            self.assertEqual(result['env_site'], 'unchanged')
        self.assertEqual(path.read_text(), before.replace('10.2.3.5', '10.2.3.4'))
        self.assertEqual(path.stat().st_mode & 0o777, 0o750)
        backups = list(path.parent.glob('env-site.sh.dss-configure-backup-*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), before)
        self.assertEqual(client.saves, 1)
        props = {item['key']: item['value']
                 for item in client.raw['sparkSettings']['executionConfigs'][0]['conf']}
        self.assertEqual(props['spark.driver.host'], '10.2.3.4')

    def test_spark_refuses_ambiguous_env_site_before_api_update(self):
        path = self.config.data_dir / 'bin' / 'env-site.sh'
        path.parent.mkdir()
        before = 'export DKU_BACKEND_EXT_HOST=10.2.3.5\nexport DKU_BACKEND_EXT_HOST=10.2.3.6\n'
        path.write_text(before)
        client = FakeClient()
        with patch('dss_configure.tasks.runtime_configs.network_snapshot',
                   return_value=({'10.2.3.4'}, '10.2.3.4')):
            with self.assertRaisesRegex(ConfigureError, 'at most one simple'):
                configure_spark(client, self.config, {}, self.log)
        self.assertEqual(path.read_text(), before)
        self.assertEqual(client.reads, 0)

    def test_cli_key_cleanup_success_and_failed_validation(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                bundle = deepcopy(self.bundle)
                if fail:
                    bundle['executionConfigs'][0]['imageBuildConfig'] = 'missing'
                args = dss_configure.build_parser().parse_args(['--configure-containers'])
                client = FakeClient()
                @contextmanager
                def fake_client(*unused):
                    yield client
                with patch('dss_configure.cli.load_config', return_value=self.config), patch('dss_configure.cli.load_runtime_definitions', return_value=bundle), patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temporary","key":"private-credential"}]','']) as cli, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(dss_configure.run(args, self.log), int(fail))
                self.assertEqual(cli.call_args.args[1], ['api-key-delete','temporary'])
                self.assertEqual(client.saves, 0 if fail else 1)
                self.assertNotIn('private-credential', repr(self.log.record.call_args_list))

    def test_bad_definition_fails_before_bootstrap_or_key_creation(self):
        args = dss_configure.build_parser().parse_args(['--configure-spark'])
        with patch('dss_configure.cli.load_config', return_value=self.config), patch('dss_configure.cli.load_runtime_definitions', side_effect=ConfigureError('invalid definition')), patch('dss_configure.cli.bootstrap') as bootstrap, patch('dss_configure.cli.temporary_admin_key') as key, redirect_stderr(io.StringIO()):
            self.assertEqual(dss_configure.run(args, self.log), 1)
        bootstrap.assert_not_called()
        key.assert_not_called()
