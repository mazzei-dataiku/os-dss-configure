"""Feature preparation preserves private files and never starts DSS work."""
from tests import ROOT
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from dss_configure import cli as dss_configure
from dss_configure.lib.config import ConfigureError
from dss_configure.lib.feature_setup import enable_feature, FEATURES
from dss_configure.tasks.runtime_configs import load_runtime_definitions
from dss_configure.tasks.connections import load_connection



class FeatureSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project=Path(self.temp.name)/'toolkit with spaces'
        self.project.mkdir()
        shutil.copytree(ROOT/'examples',self.project/'examples')
        self.output=[]

    def enable(self,feature):
        return enable_feature(feature,self.project,output=self.output.append)

    def test_each_feature_creates_expected_private_json_and_run_hints(self):
        expected={'connections':1,'messaging-channels':3,'clusters':1,'plugins':1,'docker':7,'containers':4,'spark':3,'cgroups':1,'mus':0}
        for feature in FEATURES:
            with self.subTest(feature=feature):
                result=self.enable(feature)
                self.assertEqual(result['created'],expected[feature])
                self.assertEqual(result['kept'],0)
                self.assertIn('No DSS settings were applied.', '\n'.join(self.output))
        for path in (self.project/'definitions').rglob('*.json'):
            json.loads(path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertFalse((self.project/'config.json').exists())
        self.assertFalse((self.project/'logs').exists())
        self.assertNotIn('README.md',[path.name for path in (self.project/'definitions').rglob('*')])
        self.assertEqual(load_connection('my-snowflake',self.project/'definitions/connections')['type'],'Snowflake')
        for domain in ('containers','spark'):
            self.assertTrue(load_runtime_definitions(domain,self.project/'definitions'/domain)['buildConfigs'])

    def test_rerun_keeps_existing_private_content_mode_and_timestamp(self):
        self.enable('messaging-channels')
        path=self.project/'definitions/messaging_channels/corporate-smtp.json'
        path.write_text('private-password-not-even-valid-json')
        path.chmod(0o640)
        before=(path.read_bytes(),path.stat().st_mtime_ns,path.stat().st_mode)
        self.output.clear()
        self.assertEqual(self.enable('messaging-channels'),{'created':0,'kept':3})
        self.assertEqual(before,(path.read_bytes(),path.stat().st_mtime_ns,path.stat().st_mode))
        self.assertNotIn('private-password-not-even-valid-json','\n'.join(self.output))

    def test_new_missing_example_is_added_without_overwriting_existing_ones(self):
        self.enable('containers')
        retained=self.project/'definitions/containers/settings.json'
        retained.write_text('{"cdeEnabled":false}')
        new=self.project/'examples/containers/execution-configs/new-pool.json'
        original=json.loads((new.parent/'k8s-nongpu.json').read_text())
        original['name']='new-pool'
        new.write_text(json.dumps(original))
        self.assertEqual(self.enable('containers'),{'created':1,'kept':4})
        self.assertEqual(retained.read_text(),'{"cdeEnabled":false}')
        self.assertTrue((self.project/'definitions/containers/execution-configs/new-pool.json').exists())

    def test_legacy_local_file_is_preserved_instead_of_shadowed(self):
        path=self.project/'definitions/connections/local/my-snowflake.json'
        path.parent.mkdir(parents=True)
        path.write_text('private-legacy-password')
        self.assertEqual(self.enable('connections'),{'created':0,'kept':1})
        self.assertFalse((path.parent.parent/'my-snowflake.json').exists())
        self.assertIn('vi definitions/connections/local/my-snowflake.json','\n'.join(self.output))
        self.assertNotIn('private-legacy-password','\n'.join(self.output))

    def test_preflight_refuses_symlinked_directory_and_file_targets(self):
        outside=Path(self.temp.name)/'outside'
        outside.mkdir()
        definitions=self.project/'definitions'
        definitions.symlink_to(outside)
        with self.assertRaises(ConfigureError):
            self.enable('connections')
        self.assertEqual(list(outside.iterdir()),[])
        definitions.unlink()
        target=definitions/'connections/my-snowflake.json'
        target.parent.mkdir(parents=True)
        target.symlink_to(outside/'not-created.json')
        with self.assertRaises(ConfigureError):
            self.enable('connections')
        self.assertFalse((outside/'not-created.json').exists())

    def test_preflight_missing_source_or_path_collision_writes_no_files(self):
        source=self.project/'examples/messaging_channels/example-slack.json'
        source.unlink()
        with self.assertRaises(ConfigureError):
            self.enable('messaging-channels')
        self.assertFalse((self.project/'definitions').exists())
        (self.project/'definitions').write_text('keep')
        with self.assertRaises(ConfigureError):
            self.enable('connections')
        self.assertEqual((self.project/'definitions').read_text(),'keep')

    def test_publication_race_does_not_replace_newly_existing_file(self):
        def race(source,destination):
            Path(destination).write_text('concurrent-local-value')
            raise FileExistsError()
        with patch('dss_configure.lib.feature_setup.os.link',side_effect=race):
            result=self.enable('connections')
        self.assertEqual(result,{'created':0,'kept':1})
        path=self.project/'definitions/connections/my-snowflake.json'
        self.assertEqual(path.read_text(),'concurrent-local-value')
        self.assertEqual(list(path.parent.glob('.enable-*')),[])

    def test_source_json_failure_aborts_before_creating_definitions(self):
        (self.project/'examples/connections/example-snowflake.json').write_text('invalid-json-with-private-value')
        with self.assertRaises(ConfigureError) as error:
            self.enable('connections')
        self.assertNotIn('private-value',str(error.exception))
        self.assertFalse((self.project/'definitions').exists())

    def test_cli_works_before_config_without_logs_bootstrap_or_keys(self):
        stdout=io.StringIO()
        with patch('dss_configure.cli.project_root',return_value=self.project), patch('dss_configure.cli.RunLog') as log, patch('dss_configure.cli.load_config') as config, patch('dss_configure.cli.bootstrap') as bootstrap, patch('dss_configure.cli.temporary_admin_key') as key, redirect_stdout(stdout):
            self.assertEqual(dss_configure.main(['--enable','messaging-channels']),0)
        log.assert_not_called()
        config.assert_not_called()
        bootstrap.assert_not_called()
        key.assert_not_called()
        self.assertIn('--add-messaging-channel corporate-smtp --pass',stdout.getvalue())
        self.assertIn("cd '",stdout.getvalue())
        self.assertFalse((self.project/'logs').exists())

    def test_invalid_feature_and_incompatible_actions_have_no_side_effects(self):
        for args in [ ['--enable','unknown'], ['--enable','spark','--test'], ['--enable','spark','--pass'] ]:
            with self.subTest(args=args),patch('dss_configure.cli.enable_feature') as enable,patch('dss_configure.cli.RunLog') as log,redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                dss_configure.main(args)
            enable.assert_not_called()
            log.assert_not_called()

    def test_cli_os_error_reports_failure_without_logging(self):
        stderr=io.StringIO()
        with patch('dss_configure.cli.project_root',return_value=self.project), patch('dss_configure.cli.enable_feature',side_effect=PermissionError('private-value')),patch('dss_configure.cli.RunLog') as log,redirect_stderr(stderr):
            self.assertEqual(dss_configure.main(['--enable','spark']),1)
        self.assertNotIn('private-value',stderr.getvalue())
        log.assert_not_called()
