"""Checkout launcher, runtime preservation, and privileged routing boundaries."""
from tests import ROOT
from contextlib import redirect_stdout, redirect_stderr
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from dss_configure import cli
from dss_configure.lib.config import ConfigureError
from dss_configure.lib.runlog import RunLog
from dss_configure.lib.runtime import prepare_runtime


class PackagedLayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=(Path(self.temp.name)/'toolkit with spaces').resolve()
        self.root.mkdir()

    def test_setup_routes_without_api_or_runlog(self):
        with patch('dss_configure.cli.project_root',return_value=self.root),patch('dss_configure.cli.activate_cache',return_value=[]),patch('dss_configure.setup_config.main',return_value=0) as wizard,patch('dss_configure.cli.RunLog') as log,patch('dss_configure.cli.bootstrap') as bootstrap,patch('dss_configure.cli.temporary_admin_key') as key:
            self.assertEqual(cli.main(['--setup']),0)
        wizard.assert_called_once_with([],project=self.root)
        log.assert_not_called()
        bootstrap.assert_not_called()
        key.assert_not_called()

    def test_os_routes_bypass_runtime_cache_dss_bootstrap_and_api_keys(self):
        for flag,operation in [('--setup-mus-os','MUS'),('--setup-cgroups-os','cgroups')]:
            with self.subTest(flag=flag),patch('dss_configure.cli.project_root',return_value=self.root),patch('dss_configure.host.setup.main',return_value=0) as host,patch('dss_configure.cli.activate_cache') as cache,patch('dss_configure.cli.RunLog') as log,patch('dss_configure.cli.bootstrap') as bootstrap,patch('dss_configure.cli.temporary_admin_key') as key:
                self.assertEqual(cli.main([flag]),0)
                host.assert_called_once_with(operation,self.root/'dss_configure.py',[],project=self.root,invocation=[flag])
                cache.assert_not_called()
                log.assert_not_called()
                bootstrap.assert_not_called()
                key.assert_not_called()

    def test_help_and_invalid_combinations_create_no_runtime(self):
        for args in [[],['-h'],['--setup','--test'],['--setup-mus-os','--pass']]:
            with self.subTest(args=args),patch('dss_configure.cli.activate_cache') as cache,redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
                if not args:
                    self.assertEqual(cli.main(args),0)
                else:
                    with self.assertRaises(SystemExit):
                        cli.main(args)
                cache.assert_not_called()

    def test_preserve_legacy_logs_cache_and_local_configuration(self):
        config=self.root/'config.json'
        config.write_text('{"private":"preserve-config"}')
        definition=self.root/'definitions/site/custom.json'
        definition.parent.mkdir(parents=True)
        definition.write_text('private-local-definition')
        logs=self.root/'logs'
        logs.mkdir(mode=0o700)
        log=logs/'historic.log'
        log.write_text('private-historic-log')
        log.chmod(0o600)
        for relative in ('__pycache__','lib/__pycache__','tasks/__pycache__','os/__pycache__'):
            path=self.root/relative
            path.mkdir(parents=True)
            (path/'old.pyc').write_bytes(b'old-bytecode')
        custom=self.root/'lib/customer-note.txt'
        custom.write_text('keep-other-untracked-content')
        base,cache,archives=prepare_runtime(self.root)
        self.assertEqual((base,cache),(self.root/'runtime',self.root/'runtime/cache'))
        self.assertEqual(len(archives),5)
        self.assertEqual((base/'legacy-logs/historic.log').read_text(),'private-historic-log')
        self.assertEqual((base/'legacy-logs/historic.log').stat().st_mode & 0o777,0o600)
        self.assertEqual((cache/'legacy-root/old.pyc').read_bytes(),b'old-bytecode')
        self.assertEqual(custom.read_text(),'keep-other-untracked-content')
        self.assertEqual(config.read_text(),'{"private":"preserve-config"}')
        self.assertEqual(definition.read_text(),'private-local-definition')
        self.assertFalse(logs.exists())
        self.assertFalse((self.root/'tasks').exists())
        self.assertFalse((self.root/'os').exists())
        self.assertEqual(prepare_runtime(self.root)[2],[])

    def test_archive_collision_preserves_both_versions(self):
        (self.root/'runtime').mkdir(mode=0o700)
        existing=self.root/'runtime/legacy-logs'
        existing.mkdir()
        (existing/'old.log').write_text('first-history')
        (self.root/'logs').mkdir(mode=0o700)
        (self.root/'logs/old.log').write_text('second-history')
        _,_,archives=prepare_runtime(self.root)
        self.assertEqual((existing/'old.log').read_text(),'first-history')
        self.assertEqual((Path(archives[0])/'old.log').read_text(),'second-history')
        self.assertNotEqual(Path(archives[0]),existing)

    def test_symlinked_runtime_or_legacy_paths_are_left_untouched(self):
        outside=Path(self.temp.name)/'outside'
        outside.mkdir()
        (outside/'private').write_text('preserve')
        runtime=self.root/'runtime'
        runtime.symlink_to(outside)
        with self.assertRaises(ConfigureError):
            prepare_runtime(self.root)
        runtime.unlink()
        (self.root/'logs').symlink_to(outside)
        with self.assertRaises(ConfigureError):
            prepare_runtime(self.root)
        self.assertEqual((outside/'private').read_text(),'preserve')
        self.assertTrue((self.root/'logs').is_symlink())

    def test_service_logs_use_runtime_and_external_root_logs_keep_their_path(self):
        log=RunLog(self.root,['--test'])
        try:
            self.assertEqual(log.path.parent,self.root/'runtime/logs')
            self.assertEqual(log.path.stat().st_mode & 0o777,0o600)
        finally:
            log.close()
        external=Path(self.temp.name)/'host-install'
        external.mkdir()
        rootlog=RunLog(external,['--setup-mus-os'],command_path=self.root/'dss_configure.py',log_directory=external/'logs')
        try:
            self.assertEqual(rootlog.path.parent,external/'logs')
            self.assertIn('--setup-mus-os',rootlog.path.read_text())
            self.assertFalse((external/'runtime').exists())
        finally:
            rootlog.close()

    def copy_checkout(self):
        for name in ('src','examples'):
            shutil.copytree(ROOT/name,self.root/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy2(ROOT/'dss_configure.py',self.root/'dss_configure.py')

    def subprocess_env(self):
        env=dict(os.environ)
        for key in ('PYTHONPYCACHEPREFIX','PYTHONDONTWRITEBYTECODE','PYTHONPATH','DSS_CONFIGURE_LOG_NAME','DSS_CONFIGURE_LOG_ANNOUNCED'):
            env.pop(key,None)
        return env

    def test_real_launcher_from_other_cwd_initializes_only_private_definitions_cache(self):
        self.copy_checkout()
        command=[sys.executable,str(self.root/'dss_configure.py'),'--enable','connections']
        result=subprocess.run(command,cwd=self.temp.name,env=self.subprocess_env(),capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue((self.root/'definitions/connections/my-snowflake.json').is_file())
        self.assertFalse((self.root/'config.json').exists())
        self.assertFalse((self.root/'runtime/logs').exists())
        self.assertFalse(list(self.root.rglob('__pycache__')))
        self.assertIn('python3 dss_configure.py --setup',result.stdout)

    def test_real_setup_uses_checkout_root_and_keeps_caches_under_runtime(self):
        self.copy_checkout()
        result=subprocess.run([sys.executable,str(self.root/'dss_configure.py'),'--setup'],cwd=self.temp.name,env=self.subprocess_env(),input='\n'*100,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('No changes saved.',result.stdout)
        self.assertNotIn('Run log:',result.stderr)
        self.assertFalse((self.root/'config.json').exists())
        self.assertTrue(list((self.root/'runtime/cache').rglob('*.pyc')))
        self.assertFalse(list(self.root.rglob('__pycache__')))

    def test_real_help_creates_no_runtime_or_bytecode(self):
        self.copy_checkout()
        result=subprocess.run([sys.executable,str(self.root/'dss_configure.py'),'-h'],cwd=self.temp.name,env=self.subprocess_env(),capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('--setup-mus-os',result.stdout)
        self.assertFalse((self.root/'runtime').exists())
        self.assertFalse(list(self.root.rglob('__pycache__')))

    def test_unsafe_log_directory_fails_cleanly_before_config_or_key_creation(self):
        outside=Path(self.temp.name)/'outside-logs'
        outside.mkdir()
        (self.root/'runtime').mkdir(mode=0o700)
        (self.root/'runtime/logs').symlink_to(outside)
        stderr=io.StringIO()
        with patch('dss_configure.cli.project_root',return_value=self.root),patch('dss_configure.cli.load_config') as config,patch('dss_configure.cli.temporary_admin_key') as key,redirect_stderr(stderr):
            self.assertEqual(cli.main(['--test']),1)
        config.assert_not_called()
        key.assert_not_called()
        self.assertIn('Cannot create a private run log',stderr.getvalue())
        self.assertEqual(list(outside.iterdir()),[])
