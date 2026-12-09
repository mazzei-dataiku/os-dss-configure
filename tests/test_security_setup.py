"""Host-file simulations and fake SDK tests; never execute privileged commands."""
from tests import ROOT
from dataclasses import replace
from copy import deepcopy
import io
from contextlib import redirect_stderr
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from dss_configure.lib.config import Config, ConfigureError, load_config, config_from_dict
from dss_configure.lib.hostfiles import patch_ini, read_ini, regular_file, shell_values, write_atomic
from dss_configure.host.setup import Host, setup_mus, setup_cgroups, main as host_main
from dss_configure.lib.security_config import mus_settings, cgroup_settings
from dss_configure.lib.settings import update_section
from dss_configure.tasks.cgroups import configure_cgroups, merge_settings
from dss_configure.tasks.mus import configure_mus
from dss_configure import cli as dss_configure


class PrivilegeTests(unittest.TestCase):
    def test_nonroot_prints_root_session_alternative_without_loading_config(self):
        for operation in ('MUS', 'cgroups'):
            with self.subTest(operation=operation), patch('dss_configure.host.setup.sys.platform', 'linux'), patch('dss_configure.host.setup.os.geteuid', return_value=1000), patch('dss_configure.host.setup.load_config') as load, redirect_stderr(io.StringIO()) as output:
                self.assertEqual(host_main(operation, '/tmp/toolkit/dss_configure.py', []), 1)
                load.assert_not_called()
                self.assertIn('su -', output.getvalue())
                self.assertIn('python3 /', output.getvalue())
                self.assertIn('No configuration changes made', output.getvalue())

    def test_direct_root_enters_setup_without_using_sudo(self):
        with patch('dss_configure.host.setup.sys.platform', 'linux'), patch('dss_configure.host.setup.os.geteuid', return_value=0), patch('dss_configure.host.setup.load_config', side_effect=ConfigureError('test boundary')) as load, patch('dss_configure.host.setup.subprocess.run') as command, redirect_stderr(io.StringIO()) as output:
            self.assertEqual(host_main('MUS', '/tmp/toolkit/dss_configure.py', []), 1)
            load.assert_called_once()
            command.assert_not_called()
            self.assertIn('test boundary', output.getvalue())
            self.assertNotIn('Root privileges are required', output.getvalue())


class FileTests(unittest.TestCase):
    def test_ini_update_preserves_comments_unknown_settings_and_lists(self):
        text = '# header\n[users]\nallowed_user_groups = legacy;other\nauto_create_users = no\ncustom = keep\n\n[dirs]\ndss_datadir = /data/dss\nadditional_allowed_file_dirs = /old;/sys/fs/cgroup/DSS\n\n[unrelated]\nsecret = untouched\n'
        changed = patch_ini(text, {'users': {'allowed_user_groups': 'dss_users', 'auto_create_users': 'yes'},
                                   'dirs': {'additional_allowed_file_dirs': '/sys/fs/cgroup/DSS'}},
                            union={('users', 'allowed_user_groups'), ('dirs', 'additional_allowed_file_dirs')})
        parser = read_ini(changed)
        self.assertEqual(parser['users']['allowed_user_groups'], 'legacy;other;dss_users')
        self.assertEqual(parser['dirs']['additional_allowed_file_dirs'], '/old;/sys/fs/cgroup/DSS')
        self.assertIn('# header', changed)
        self.assertIn('custom = keep', changed)
        self.assertIn('[unrelated]\nsecret = untouched', changed)
        self.assertEqual(patch_ini(changed, {'users': {'allowed_user_groups': 'dss_users'}}, union={('users', 'allowed_user_groups')}), changed)

    def test_multiline_managed_setting_updated_without_stale_continuations(self):
        changed = patch_ini('[users]\nallowed_user_groups = one;\n    two\n# keep\nfoo = bar\n',
                            {'users': {'allowed_user_groups': 'three'}}, union={('users', 'allowed_user_groups')})
        self.assertEqual(read_ini(changed)['users']['allowed_user_groups'], 'one;two;three')
        self.assertIn('# keep\nfoo = bar', changed)

    def test_duplicate_ini_settings_fail(self):
        with self.assertRaises(ConfigureError):
            patch_ini('[users]\nx=1\nx=2\n', {'users': {'x': '3'}})

    def test_atomic_backup_and_noop(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root).resolve() / 'security.ini'
            path.write_text('original\n')
            path.chmod(0o640)
            self.assertTrue(write_atomic(path, 'changed\n'))
            backup = list(Path(root).resolve().glob('*.dss-configure-backup-*'))
            self.assertEqual(len(backup), 1)
            self.assertEqual(backup[0].read_text(), 'original\n')
            self.assertEqual(backup[0].stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertFalse(write_atomic(path, 'changed\n'))
            self.assertEqual(len(list(Path(root).resolve().glob('*.dss-configure-backup-*'))), 1)

    def test_symlink_system_file_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root).resolve() / 'target'
            target.write_text('keep')
            alias = Path(root).resolve() / 'alias'
            alias.symlink_to(target)
            with self.assertRaises(ConfigureError):
                write_atomic(alias, 'changed')
            self.assertEqual(target.read_text(), 'keep')

    def test_nonroot_owned_security_file_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root).resolve() / 'security.ini'
            path.write_text('[dirs]\n')
            if os.geteuid() == 0:
                os.chown(path, 10000, os.getgid())
            with self.assertRaises(ConfigureError):
                regular_file(path, root_owned=True)

    def test_unsafe_config_and_missing_budget_rejected(self):
        with self.assertRaises(ConfigureError):
            mus_settings(Config(Path('/data/dss'), mus={'additional_allowed_file_dirs': ['/ok\n[users]']}))
        with self.assertRaises(ConfigureError):
            cgroup_settings(Config(Path('/data/dss'), cgroups={}), require_limit=True)
        with self.assertRaises(ConfigureError):
            cgroup_settings(Config(Path('/data/dss'), cgroups={'name': '../other'}))

    def test_user_mapping_requires_an_explicit_supported_mode(self):
        self.assertEqual(mus_settings(Config(Path('/data/dss'), mus={}))['user_mapping'], 'preserve')
        with self.assertRaises(ConfigureError):
            mus_settings(Config(Path('/data/dss'), mus={'user_mapping': 'replace_all'}))

    def test_service_manager_validation_and_backward_compatibility(self):
        self.assertEqual(config_from_dict({'data_dir': '/data/dss'}).service_manager, 'systemd')
        self.assertEqual(config_from_dict({'data_dir': '/data/dss', 'service_manager': 'fleet_manager'}).service_manager, 'fleet_manager')
        with self.assertRaises(ConfigureError):
            config_from_dict({'data_dir': '/data/dss', 'service_manager': 'unknown'})

    def test_old_config_remains_valid_and_template_loads(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root).resolve() / 'config.json'
            path.write_text('{"data_dir":"/data/dss"}')
            self.assertIsNone(load_config(path).mus)
        config = load_config(ROOT / 'examples/config.example.json')
        self.assertTrue(mus_settings(config)['auto_create_users'])
        self.assertIsNone(cgroup_settings(config)['memory_limit'])


class HostTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.data = self.root / 'data'
        (self.data / 'config').mkdir(parents=True)
        (self.data / 'bin').mkdir()
        (self.data / 'dss-version.json').write_text('{"product_version":"15.3.0"}')
        (self.data / 'install.ini').write_text('[general]\ninstallid = TEST_ID\n')
        (self.data / 'config/dip.properties').write_text('other.setting=keep\n')
        self.boot = self.root / 'etc/dataiku/TEST_ID/dataiku-boot.conf'
        self.boot.parent.mkdir(parents=True)
        self.boot.write_text('DSS_DATADIR="' + str(self.data) + '"\nDSS_USER=dataiku\nDSS_CGROUPS=legacy\nDSS_JAVA_OPTS="$EXISTING"\n')
        self.security = self.root / 'etc/dataiku-security/TEST_ID/security-config.ini'
        self.security.parent.mkdir(parents=True)
        self.original = '# keep policy\n[users]\nallowed_user_groups=legacy\ncustom=unchanged\n[dirs]\ndss_datadir=' + str(self.data) + '\nadditional_allowed_file_dirs=/existing\n[other]\npolicy=preserve\n'
        self.security.write_text(self.original)
        self.generated = '[users]\nallowed_user_groups=installer\nnew_installer_option=keep\n[dirs]\ndss_datadir=' + str(self.data) + '\nadditional_allowed_file_dirs=\n'
        self.install_fails = False
        self.active = False
        self.commands = []
        self.config = Config(self.data, dss_user='dataiku', mus={'auto_created_users_home_base': str(self.root / 'homes'),
                                                               'auto_created_users_link_home_dir': str(self.root / 'links')},
                             cgroups={'memory_limit': '10g'})
        def runner(args, **kwargs):
            self.commands.append(args)
            if args[0] == 'systemctl':
                return subprocess.CompletedProcess(args, 0 if self.active else 3, 'active\n' if self.active else 'inactive\n', '')
            if args[0] == 'runuser':
                return subprocess.CompletedProcess(args, 1, 'DSS is not running\n', '')
            if args[1:2] == ['install-impersonation']:
                self.security.write_text(self.generated)
                return subprocess.CompletedProcess(args, 1 if self.install_fails else 0, '', '')
            return subprocess.CompletedProcess(args, 0, '', '')
        self.host = Host(self.root, runner)
        self.log = MagicMock()
        owner_uid = os.getuid() or 10000
        if os.geteuid() == 0:
            os.chown(self.data, owner_uid, os.getgid())
        self.owner = SimpleNamespace(pw_uid=owner_uid, pw_gid=os.getgid(), pw_name='dataiku')
        self.patches = [patch('dss_configure.host.setup.pwd.getpwnam', return_value=self.owner),
                        patch('dss_configure.host.setup.grp.getgrnam', return_value=SimpleNamespace(gr_gid=os.getgid())),
                        patch('dss_configure.host.setup.regular_file', side_effect=lambda path, root_owned=False: regular_file(path)),
                        patch('dss_configure.host.setup.private_host_directory', side_effect=lambda path, mode=0o755: Path(path).mkdir(mode=mode, exist_ok=True))]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def test_mus_reinstall_preserves_old_policy_and_installer_additions(self):
        result = setup_mus(self.config, self.host, self.log)
        self.assertEqual(result['status'], 'mus_os_ready')
        parser = read_ini(self.security.read_text())
        self.assertEqual(parser['users']['allowed_user_groups'], 'legacy;dss_users')
        self.assertEqual(parser['users']['custom'], 'unchanged')
        self.assertNotIn('user_mapping', parser['users'])
        self.assertEqual(parser['users']['new_installer_option'], 'keep')
        self.assertEqual(parser['other']['policy'], 'preserve')
        self.assertEqual(parser['dirs']['additional_allowed_file_dirs'], '/existing;/sys/fs/cgroup/DSS')
        self.assertEqual(parser['users']['auto_create_users'], 'yes')
        self.assertIn('# keep policy', self.security.read_text())
        self.assertIn('other.setting=keep', (self.data / 'config/dip.properties').read_text())
        self.assertTrue(any(p.read_text() == self.original for p in self.security.parent.glob('*.dss-configure-backup-*')))
        self.assertFalse(any('restart' in args or 'start' in args or 'stop' in args for args in self.commands))

    def test_mus_does_not_require_a_boot_configuration(self):
        self.boot.unlink()
        result = setup_mus(self.config, self.host, self.log)
        self.assertEqual(result['status'], 'mus_os_ready')
        self.assertFalse(self.boot.exists())
        self.assertEqual(read_ini(self.security.read_text())['other']['policy'], 'preserve')

    def test_mus_without_systemd_unit_still_checks_instance_processes(self):
        self.boot.unlink()
        runner = self.host.runner
        def no_unit(args, **kwargs):
            if args[0] == 'systemctl':
                return subprocess.CompletedProcess(args, 4, 'unknown\n', '')
            return runner(args, **kwargs)
        self.host.runner = no_unit
        self.assertEqual(setup_mus(self.config, self.host, self.log)['status'], 'mus_os_ready')
        self.assertTrue(any(args[0] == 'runuser' for args in self.commands))

    def test_mus_without_boot_still_rejects_active_service(self):
        self.boot.unlink()
        self.active = True
        with self.assertRaises(ConfigureError):
            setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)
        self.assertFalse(any('install-impersonation' in args for args in self.commands))

    def test_unrecognized_process_status_is_rejected(self):
        runner = self.host.runner
        def unknown(args, **kwargs):
            if args[0] == 'runuser':
                return subprocess.CompletedProcess(args, 1, 'Unable to read status\n', '')
            return runner(args, **kwargs)
        self.host.runner = unknown
        with self.assertRaisesRegex(ConfigureError, 'Could not verify DSS is stopped'):
            setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)

    def test_cgroups_missing_boot_reports_prerequisite_without_creating_it(self):
        self.boot.unlink()
        with self.assertRaisesRegex(ConfigureError, 'install-boot.sh'):
            setup_cgroups(self.config, self.host, self.log)
        self.assertFalse(self.boot.exists())
        self.assertEqual(self.security.read_text(), self.original)

    def test_fleet_manager_mus_skips_systemctl_and_boot_file(self):
        self.boot.unlink()
        config = replace(self.config, service_manager='fleet_manager')
        runner = self.host.runner
        def fm_runner(args, **kwargs):
            if args[0] == 'systemctl':
                self.fail('Fleet Manager mode must not invoke systemctl')
            return runner(args, **kwargs)
        self.host.runner = fm_runner
        self.assertEqual(setup_mus(config, self.host, self.log)['status'], 'mus_os_ready')
        self.assertTrue(any(args[0] == 'runuser' for args in self.commands))
        self.assertFalse(self.boot.exists())

    def test_fleet_manager_still_rejects_running_dss(self):
        config = replace(self.config, service_manager='fleet_manager')
        runner = self.host.runner
        def running(args, **kwargs):
            if args[0] == 'runuser':
                return subprocess.CompletedProcess(args, 0, 'backend RUNNING pid 123\n', '')
            return runner(args, **kwargs)
        self.host.runner = running
        with self.assertRaisesRegex(ConfigureError, 'Fleet Manager maintenance'):
            setup_mus(config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)
        self.assertFalse(any('install-impersonation' in args or args[0] == 'systemctl' for args in self.commands))

    def test_exact_stopped_supervisor_message_accepted_on_either_stream(self):
        runner = self.host.runner
        for manager in ('systemd', 'fleet_manager'):
            for stream in ('stdout', 'stderr'):
                with self.subTest(manager=manager, stream=stream):
                    def stopped(args, **kwargs):
                        if args[0] == 'runuser':
                            message = 'dss: DSS supervisor is not running\n'
                            return subprocess.CompletedProcess(args, 1, message if stream == 'stdout' else '', message if stream == 'stderr' else '')
                        return runner(args, **kwargs)
                    self.host.runner = stopped
                    result = setup_mus(replace(self.config, service_manager=manager), self.host, self.log)
                    self.assertEqual(result['status'], 'mus_os_ready')

    def test_running_process_on_stderr_overrides_stopped_stdout(self):
        runner = self.host.runner
        def contradictory(args, **kwargs):
            if args[0] == 'runuser':
                return subprocess.CompletedProcess(args, 1, 'backend STOPPED\n', 'nginx RUNNING pid 123\n')
            return runner(args, **kwargs)
        self.host.runner = contradictory
        with self.assertRaisesRegex(ConfigureError, 'still running'):
            setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)
        self.assertFalse(any('install-impersonation' in args for args in self.commands))

    def test_stderr_command_error_is_not_treated_as_stopped(self):
        runner = self.host.runner
        def inaccessible(args, **kwargs):
            if args[0] == 'runuser':
                return subprocess.CompletedProcess(args, 1, '', 'Permission denied\n')
            return runner(args, **kwargs)
        self.host.runner = inaccessible
        with self.assertRaisesRegex(ConfigureError, 'Could not verify DSS is stopped'):
            setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)

    def test_fleet_manager_cgroups_prepares_directly_and_preserves_security(self):
        config = replace(self.config, service_manager='fleet_manager')
        self.boot.unlink()
        mountinfo = self.host.path('/proc/self/mountinfo')
        mountinfo.parent.mkdir(parents=True)
        mountinfo.write_text('fixture')
        with patch('dss_configure.host.cgroups.prepare', return_value={'changed': True, 'hierarchy': '/sys/fs/cgroup/DSS'}) as prepare:
            result = setup_cgroups(config, self.host, self.log)
        self.assertEqual(result['status'], 'cgroups_fm_ready')
        prepare.assert_called_once_with(self.host.path('/sys/fs/cgroup'), 'DSS', self.owner, 'fixture')
        self.assertFalse(self.boot.exists())
        self.assertFalse(any(args[0] == 'systemctl' for args in self.commands))
        parser = read_ini(self.security.read_text())
        self.assertEqual(parser['users']['allowed_user_groups'], 'legacy')
        self.assertEqual(parser['dirs']['additional_allowed_file_dirs'], '/existing;/sys/fs/cgroup/DSS')
        self.assertIn('no startup hook was registered', result['persistence'])

    def test_fleet_manager_cgroups_requires_mus_before_kernel_changes(self):
        self.security.unlink()
        with patch('dss_configure.host.cgroups.prepare') as prepare:
            with self.assertRaises(ConfigureError):
                setup_cgroups(replace(self.config, service_manager='fleet_manager'), self.host, self.log)
        prepare.assert_not_called()

    def test_fleet_manager_cgroups_rejects_running_dss_before_kernel_changes(self):
        runner = self.host.runner
        def running(args, **kwargs):
            if args[0] == 'runuser':
                return subprocess.CompletedProcess(args, 0, 'backend RUNNING\n', '')
            return runner(args, **kwargs)
        self.host.runner = running
        with patch('dss_configure.host.cgroups.prepare') as prepare:
            with self.assertRaisesRegex(ConfigureError, 'still running'):
                setup_cgroups(replace(self.config, service_manager='fleet_manager'), self.host, self.log)
        prepare.assert_not_called()

    def test_mus_repeat_does_not_duplicate_allowed_groups_or_dirs(self):
        setup_mus(self.config, self.host, self.log)
        first = self.security.read_text()
        setup_mus(self.config, self.host, self.log)
        self.assertEqual(first, self.security.read_text())

    def test_installer_failure_restores_prior_security_policy(self):
        self.install_fails = True
        with self.assertRaises(ConfigureError):
            setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)

    def test_installer_removing_file_then_failing_restores_policy(self):
        runner = self.host.runner
        def removing(args, **kwargs):
            if args[1:2] == ['install-impersonation']:
                self.security.unlink()
                return subprocess.CompletedProcess(args, 1, '', '')
            return runner(args, **kwargs)
        self.host.runner = removing
        with self.assertRaises(ConfigureError):
            setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)

    def test_failed_post_install_merge_restores_prior_security_policy(self):
        with patch('dss_configure.host.setup.patch_ini', side_effect=ValueError('simulated merge error')):
            with self.assertRaises(ValueError):
                setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)

    def test_running_dss_prevents_installation_and_file_changes(self):
        self.active = True
        with self.assertRaises(ConfigureError):
            setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)
        self.assertFalse(any('install-impersonation' in command for command in self.commands))

    def test_wrong_instance_security_file_is_rejected_before_install(self):
        self.security.write_text('[dirs]\ndss_datadir=/another/instance\n')
        with self.assertRaises(ConfigureError):
            setup_mus(self.config, self.host, self.log)
        self.assertFalse(any('install-impersonation' in command for command in self.commands))

    def test_manual_running_dss_is_rejected_even_when_service_inactive(self):
        runner = self.host.runner
        def manual(args, **kwargs):
            if args[0] == 'runuser':
                return subprocess.CompletedProcess(args, 0, 'backend RUNNING pid 123\n', '')
            return runner(args, **kwargs)
        self.host.runner = manual
        with self.assertRaisesRegex(ConfigureError, 'still running'):
            setup_mus(self.config, self.host, self.log)
        self.assertEqual(self.security.read_text(), self.original)

    def test_cgroups_setup_preserves_boot_values_and_mus_users(self):
        root = self.host.path('/sys/fs/cgroup')
        root.mkdir(parents=True)
        (root / 'cgroup.controllers').write_text('cpu memory io')
        setup_cgroups(self.config, self.host, self.log)
        boot = shell_values(self.boot.read_text())
        self.assertEqual(boot['DSS_CGROUPS'], 'legacy:DSS')
        self.assertEqual(boot['DSS_CGROUP_CONTROLLERS'], 'cpu memory')
        self.assertIn('DSS_JAVA_OPTS="$EXISTING"', self.boot.read_text())
        parser = read_ini(self.security.read_text())
        self.assertEqual(parser['users']['allowed_user_groups'], 'legacy')
        self.assertEqual(parser['dirs']['additional_allowed_file_dirs'], '/existing;/sys/fs/cgroup/DSS')
        before = self.boot.read_text()
        setup_cgroups(self.config, self.host, self.log)
        self.assertEqual(self.boot.read_text(), before)
        self.assertFalse((root / 'DSS').exists())  # initialized by DSS service at startup

    def test_cgroups_v1_or_missing_controllers_does_not_modify_boot(self):
        before = self.boot.read_text()
        with self.assertRaises(ConfigureError):
            setup_cgroups(self.config, self.host, self.log)
        self.assertEqual(self.boot.read_text(), before)


class FakeSettings:
    def __init__(self, client):
        self.client = client
        self.raw = deepcopy(client.raw)
    def get_raw(self): return self.raw
    def save(self):
        self.client.saved += 1
        self.client.raw = deepcopy(self.raw)


class FakeClient:
    def __init__(self, raw):
        self.raw = deepcopy(raw)
        self.saved = 0
    def get_general_settings(self): return FakeSettings(self)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.config = Config(self.root, mus={}, cgroups={'root': str(self.root / 'cgroup'), 'name': 'DSS', 'memory_limit': '10g'})

    def test_mus_preserves_custom_user_and_group_rules(self):
        original = {'enabled': False, 'userRules': [{'type': 'SINGLE_MAPPING', 'dssUser': 'admin', 'targetUnix': 'dataiku'}],
                    'groupRules': [{'type': 'custom'}], 'other': True}
        client = FakeClient({'impersonation': original, 'unrelated': {'keep': 'exact'}})
        result = configure_mus(client, self.config)
        self.assertEqual(result['status'], 'configured')
        self.assertEqual(client.raw['impersonation']['userRules'], original['userRules'])
        self.assertEqual(client.raw['impersonation']['groupRules'], original['groupRules'])
        self.assertEqual(client.raw['unrelated'], {'keep': 'exact'})
        self.assertEqual(json.loads(Path(result['backup']).read_text()), original)
        self.assertEqual(Path(result['backup']).stat().st_mode & 0o777, 0o600)
        self.assertEqual(configure_mus(client, self.config)['status'], 'unchanged')

    def test_mus_api_never_stats_root_only_security_paths(self):
        original_stat = Path.stat
        def protected_stat(path, *args, **kwargs):
            if str(path).startswith('/etc/dataiku-security'):
                raise PermissionError(13, 'root-only path')
            return original_stat(path, *args, **kwargs)
        client = FakeClient({'impersonation': {'enabled': False}})
        with patch.object(Path, 'stat', protected_stat):
            result = configure_mus(client, self.config)
        self.assertEqual(result['status'], 'configured')
        self.assertTrue(client.raw['impersonation']['enabled'])
        self.assertIn('does not inspect root-only', result['os_setup_validation'])

    def test_explicit_prefix_mapping_is_first_and_preserves_existing_rules(self):
        config = replace(self.config, mus={'user_mapping': 'prefix'})
        old = [{'type': 'IDENTITY'}, {'scope': 'PROJECT', 'type': 'custom', 'projectKey': 'DEMO'}]
        groups = [{'type': 'custom-group'}]
        client = FakeClient({'impersonation': {'enabled': True, 'userRules': deepcopy(old), 'groupRules': groups, 'custom': 'keep'}})
        result = configure_mus(client, config)
        rules = client.raw['impersonation']['userRules']
        self.assertEqual(rules[0], {'scope': 'GLOBAL', 'type': 'REGEXP_RULE', 'ruleFrom': '(.*)', 'targetUnix': 'dssuser_$1', 'targetHadoop': ''})
        self.assertEqual(rules[1:], old)
        self.assertEqual(client.raw['impersonation']['groupRules'], groups)
        self.assertEqual(client.raw['impersonation']['custom'], 'keep')
        self.assertIn('shadowed', result['identity_mapping'])
        self.assertEqual(configure_mus(client, config)['status'], 'unchanged')
        self.assertEqual(client.saved, 1)

    def test_equivalent_prefix_rule_moves_to_first_with_extra_fields_intact(self):
        config = replace(self.config, mus={'user_mapping': 'prefix', 'auto_created_users_prefix': 'custom_'})
        existing = {'scope': 'GLOBAL', 'type': 'REGEXP_RULE', 'ruleFrom': '(.*)', 'targetUnix': 'custom_$1', 'extra': 'retain'}
        client = FakeClient({'impersonation': {'userRules': [{'type': 'IDENTITY'}, existing]}})
        configure_mus(client, config)
        self.assertEqual(client.raw['impersonation']['userRules'], [existing, {'type': 'IDENTITY'}])
        self.assertEqual(configure_mus(client, config)['status'], 'unchanged')

    def test_global_unix_mapping_leaves_existing_hadoop_rule_behind_it(self):
        config = replace(self.config, mus={'user_mapping': 'prefix'})
        existing = {'scope': 'GLOBAL', 'type': 'REGEXP_RULE', 'ruleFrom': '(.*)', 'targetUnix': 'dssuser_$1', 'targetHadoop': 'other_$1'}
        client = FakeClient({'impersonation': {'userRules': [deepcopy(existing)]}})
        configure_mus(client, config)
        self.assertEqual(client.raw['impersonation']['userRules'][0]['targetHadoop'], '')
        self.assertEqual(client.raw['impersonation']['userRules'][1], existing)

    def test_mus_initializes_mapping_only_when_absent(self):
        client = FakeClient({'impersonation': {'userRules': [], 'groupRules': []}})
        configure_mus(client, self.config)
        self.assertEqual(client.raw['impersonation']['userRules'][0]['targetUnix'], 'dssuser_$1')

    def test_cgroups_v2_requires_enabled_mus_before_api_save(self):
        client = FakeClient({'impersonation': {'enabled': False}})
        with self.assertRaisesRegex(ConfigureError, 'requires MUS/UIF'):
            configure_cgroups(client, self.config, self.root / 'unused.json')
        self.assertEqual(client.saved, 0)
        self.assertFalse((self.root / 'local').exists())

    def test_cgroups_preserves_other_limits_and_settings(self):
        root = self.root / 'cgroup'
        (root / 'DSS').mkdir(parents=True)
        (root / 'cgroup.controllers').write_text('cpu memory')
        for p in (root, root / 'DSS'):
            (p / 'cgroup.subtree_control').write_text('cpu memory')
        (root / 'DSS/cgroup.procs').write_text('')
        meminfo = self.root / 'meminfo'
        meminfo.write_text('MemTotal: 67108864 kB\n')
        client = FakeClient({'impersonation': {'enabled': True}, 'cgroupSettings': {'enabled': False, 'custom': 'keep',
                          'cgroups': [{'cgroupPathTemplate': 'DSS/workloads', 'limits': [{'key': 'cpu.max', 'value': '200000 100000'}]}]},
                          'unrelated': 123})
        definition = ROOT / 'examples/cgroups/example-cgroups-v2.json'
        result = configure_cgroups(client, self.config, definition, meminfo)
        self.assertEqual(result['status'], 'configured')
        settings = client.raw['cgroupSettings']
        self.assertEqual(settings['custom'], 'keep')
        self.assertEqual(settings['cgroups'][0]['limits'][0]['key'], 'cpu.max')
        self.assertEqual(settings['cgroups'][0]['limits'][1]['value'], '10g')
        self.assertEqual(settings['jobExecutionKernels']['targets'], [])
        self.assertEqual(client.raw['unrelated'], 123)
        self.assertEqual(configure_cgroups(client, self.config, definition, meminfo)['status'], 'unchanged')

    def test_conflicting_placements_are_not_silently_replaced(self):
        current = {'pythonRRecipes': {'targets': [{'cgroupPathTemplate': 'custom/user'}]}}
        desired = {'pythonRRecipes': {'targets': [{'cgroupPathTemplate': 'DSS/workloads/${user}/pythonRRecipes'}]}}
        with self.assertRaises(ConfigureError):
            update_section(FakeClient({'cgroupSettings': current}), self.config, 'cgroupSettings', lambda raw: merge_settings(raw, desired))
        self.assertFalse((self.root / 'local').exists())

    def test_existing_target_extra_fields_are_preserved(self):
        current = {'pythonMacros': {'targets': [{'cgroupPathTemplate': 'DSS/workloads/${user}/pythonMacros', 'extra': True}]}}
        desired = {'pythonMacros': {'targets': [{'cgroupPathTemplate': 'DSS/workloads/${user}/pythonMacros'}]}}
        self.assertEqual(merge_settings(deepcopy(current), desired), current)

    def test_existing_v1_is_not_migrated(self):
        with self.assertRaises(ConfigureError):
            merge_settings({'enabled': True, 'cgroupsVersion': 'CGROUPS_V1'}, {'enabled': True})

    def test_failed_readback_reports_backup_and_keeps_failure_visible(self):
        client = FakeClient({'cgroupSettings': {'enabled': False}})
        original_get = client.get_general_settings
        calls = 0
        def get():
            nonlocal calls
            calls += 1
            if calls == 3: raise RuntimeError('sensitive body')
            return original_get()
        client.get_general_settings = get
        with self.assertRaisesRegex(ConfigureError, 'Recovery copy') as error:
            update_section(client, self.config, 'cgroupSettings', lambda raw: {'enabled': True})
        self.assertNotIn('sensitive body', str(error.exception))
        self.assertEqual(len(list((self.root / 'local/dss_configure/backups').glob('*.json'))), 1)

    def test_concurrent_section_change_aborts_before_backup_or_save(self):
        client = FakeClient({'cgroupSettings': {'enabled': False}})
        first = client.get_general_settings()
        client.get_general_settings = MagicMock(side_effect=[first, FakeSettings(FakeClient({'cgroupSettings': {'other': 1}}))])
        with self.assertRaisesRegex(ConfigureError, 'concurrently'):
            update_section(client, self.config, 'cgroupSettings', lambda raw: {'enabled': True})
        self.assertEqual(client.saved, 0)
        self.assertFalse((self.root / 'local').exists())


if __name__ == '__main__': unittest.main()
