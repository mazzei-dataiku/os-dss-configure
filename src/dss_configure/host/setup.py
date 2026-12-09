"""Root-only MUS and cgroups-v2 preparation. Never stops or starts DSS."""
import argparse
import fcntl
import grp
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys

from dss_configure.paths import project_root
from dss_configure.lib.config import ConfigureError, load_config
from dss_configure.lib.hostfiles import backup_file, patch_ini, patch_shell, read_ini, regular_file, shell_values, write_atomic, restore_snapshot
from dss_configure.lib.runlog import RunLog, error_summary
from dss_configure.lib.security_config import mus_settings, cgroup_settings


class Host:
    """Filesystem and command boundary; an alternate root is for offline tests only."""
    def __init__(self, root=Path('/'), runner=subprocess.run):
        self.root = Path(root)
        self.runner = runner
        self.log = None

    def path(self, absolute):
        return self.root / str(absolute).lstrip('/')

    def command(self, args, timeout=60, allowed=(0,)):
        if self.log:
            self.log.record('host_command', command=args)
        try:
            result = self.runner(args, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            raise ConfigureError('Host command did not complete; inspect the setup log and host before retrying.') from None
        if self.log:
            self.log.record('host_command_result', executable=args[0], exit_status=result.returncode)
        if result.returncode not in allowed:
            raise ConfigureError('Host command failed: ' + args[0] + ' (exit ' + str(result.returncode) + '). No raw configuration output was logged.')
        return result


def instance(config, host):
    if not config.data_dir.is_dir() or not (config.data_dir / 'dss-version.json').is_file():
        raise ConfigureError('Configured data_dir is not an installed DSS data directory.')
    try:
        owner = pwd.getpwnam(config.dss_user) if config.dss_user else pwd.getpwuid(config.data_dir.stat().st_uid)
    except KeyError:
        raise ConfigureError('Configured DSS Linux account does not exist.') from None
    if owner.pw_uid == 0 or owner.pw_uid != config.data_dir.stat().st_uid:
        raise ConfigureError('dss_user must be the non-root owner of data_dir.')
    ini = read_ini((config.data_dir / 'install.ini').read_text())
    ids = {ini.get(s, 'installid') for s in ini.sections() if ini.has_option(s, 'installid')}
    if len(ids) != 1 or not re.fullmatch(r'[A-Za-z0-9_-]+', next(iter(ids), '')):
        raise ConfigureError('Cannot uniquely identify installid from install.ini.')
    install_id = next(iter(ids))
    return owner, install_id, host.path('/etc/dataiku-security/' + install_id + '/security-config.ini')


def validate_security(path, config):
    regular_file(path, root_owned=True)
    text = path.read_text()
    parser = read_ini(text)
    existing = parser.get('dirs', 'dss_datadir', fallback=None)
    if existing and Path(existing).resolve() != config.data_dir.resolve():
        raise ConfigureError('security-config.ini refers to another DSS data directory.')
    return text


def ensure_stopped(config, owner, host, require_service=False):
    if config.service_manager == 'systemd':
        result = host.command(['systemctl', 'is-active', config.service_name], config.command_timeout, allowed=(0, 3, 4))
        inactive = result.returncode == 3 and result.stdout.strip() in ('inactive', 'failed')
        missing = result.returncode == 4 and result.stdout.strip() in ('unknown', 'inactive')
        if not inactive and not (missing and not require_service):
            raise ConfigureError('Stop the configured DSS service first and confirm its unit exists when using boot setup. Setup never stops or restarts DSS automatically.')
    elif config.service_manager != 'fleet_manager':
        raise ConfigureError('Unsupported service_manager; use systemd or fleet_manager.')
    status = host.command(['runuser', '-u', owner.pw_name, '--', str(config.data_dir / 'bin/dss'), 'status'],
                          config.command_timeout, allowed=(0, 1, 3))
    # The DSS wrapper reports a stopped supervisor on stderr on some builds.
    # Inspect both streams, without persisting their raw contents in run logs.
    output = (status.stdout or "") + "\n" + (status.stderr or "")
    for line in output.splitlines():
        if re.search(r'\brunning\b', line, re.I) and not re.search(r'\bnot\s+running\b', line, re.I):
            raise ConfigureError('DSS processes are still running. Fleet Manager maintenance: run ' + str(config.data_dir / 'bin/dss') + ' stop as ' + owner.pw_name + ', then retry. Stopping dataiku-fm-agent.service does not stop DSS; the toolkit leaves the agent untouched.' if config.service_manager == 'fleet_manager' else 'DSS processes are still running; stop this instance before OS setup.')
    if not re.search(r'\bnot\s+running\b|\bstopped\b|\bexited\b', output, re.I):
        raise ConfigureError('Could not verify DSS is stopped from its process status; no host settings changed.')


def stopped_and_boot(config, owner, install_id, host):
    boot = host.path('/etc/dataiku/' + install_id + '/dataiku-boot.conf')
    if not boot.exists() and not boot.is_symlink():
        raise ConfigureError('Cgroups boot setup requires the DSS-managed boot configuration: ' + str(boot)
                             + '. MUS setup does not require this file. Have an administrator inspect the existing service and install/configure the Dataiku boot service (install-boot.sh) or arrange persistent cgroup delegation. No boot file was created.')
    regular_file(boot, root_owned=True)
    values = shell_values(boot.read_text())
    if Path(values.get('DSS_DATADIR', '')).resolve() != config.data_dir.resolve() or values.get('DSS_USER') != owner.pw_name:
        raise ConfigureError('Boot configuration does not match data_dir and dss_user; no changes made.')
    ensure_stopped(config, owner, host, require_service=True)
    return boot


def private_host_directory(path, mode=0o755):
    path = Path(path)
    if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
        raise ConfigureError('Refusing a symlinked host directory.')
    if not path.exists():
        path.mkdir(mode=mode, parents=False)
    info = path.stat()
    if not path.is_dir() or info.st_uid != 0 or info.st_mode & 0o022:
        raise ConfigureError('Host directory must be root-owned and not writable by group/others: ' + str(path))


def setup_mus(config, host, log):
    values = mus_settings(config)
    owner, install_id, security = instance(config, host)
    ensure_stopped(config, owner, host)
    # Validate all existing configuration and prerequisites before mutation.
    existing = validate_security(security, config) if security.exists() or security.is_symlink() else None
    groups = set(values['allowed_user_groups'])
    auto_group = values['auto_created_users_group']
    create_group = False
    for name in groups | ({auto_group} if values['auto_create_users'] else set()):
        try:
            grp.getgrnam(name)
        except KeyError:
            if values['auto_create_users'] and name == auto_group:
                create_group = True
            else:
                raise ConfigureError('Required UNIX group does not exist: ' + name) from None
    home = Path(values['auto_created_users_home_base'])
    link_home = Path(values['auto_created_users_link_home_dir'])
    if values['auto_create_users']:
        for folder in (home, link_home):
            if not folder.parent.is_dir():
                raise ConfigureError('Create the parent of the configured MUS home directory first: ' + str(folder.parent))
            if folder.exists():
                private_host_directory(folder)
    properties = config.data_dir / 'config/dip.properties'
    regular_file(properties)
    if create_group:
        host.command(['groupadd', '--', auto_group], config.command_timeout)
        log.record('group_created', group=auto_group)
    if values['auto_create_users']:
        private_host_directory(home)
        private_host_directory(link_home)
    before_info = regular_file(security) if existing is not None else None
    before_backup = backup_file(security) if existing is not None else None
    if before_backup:
        log.record('backup', path=str(before_backup))
    # Always refresh the installed security module for the active DSS version.
    # Preserve pre-existing policy even if the installer regenerates its file.
    try:
        host.command([str(config.data_dir / 'bin/dssadmin'), 'install-impersonation', owner.pw_name], config.command_timeout)
        generated = validate_security(security, config)
        base = existing if existing is not None else generated
        generated_parser = read_ini(generated)
        base_parser = read_ini(base)
        missing = {section: {key: value for key, value in generated_parser.items(section)
                             if not base_parser.has_option(section, key)} for section in generated_parser.sections()}
        base = patch_ini(base, missing)
        user_values = {key: ('yes' if value else 'no') if isinstance(value, bool) else str(value)
                       for key, value in values.items() if key not in ('additional_allowed_file_dirs', 'allowed_user_groups', 'user_mapping')}
        user_values['allowed_user_groups'] = ';'.join(values['allowed_user_groups'])
        updated = patch_ini(base, {'users': user_values,
                                  'dirs': {'dss_datadir': str(config.data_dir),
                                           'additional_allowed_file_dirs': ';'.join(values['additional_allowed_file_dirs'])}},
                            union={('users', 'allowed_user_groups'), ('dirs', 'additional_allowed_file_dirs')})
        changed = write_atomic(security, updated)
        if values['auto_create_users']:
            # Preserve all other properties; this is the location used by DSS.
            text = properties.read_text()
            key = 'dku.uif.autocreate.normalizeAndShorten'
            if not re.search(r'^\s*' + re.escape(key) + r'\s*=', text, re.M):
                write_atomic(properties, text.rstrip('\n') + '\n' + key + '=24\n')
    except (Exception, KeyboardInterrupt):
        if existing is not None:
            restore_snapshot(security, existing, before_info)
        raise
    log.record('mus_os_ready', security_config=str(security), changed=changed)
    return {'status': 'mus_os_ready', 'security_config': str(security),
            'next': 'Start DSS explicitly, then run dss_configure.py --configure-mus as its service account. Review installer prerequisites/sudoers before starting isolated workloads.'}


def setup_cgroups(config, host, log):
    values = cgroup_settings(config)
    if config.service_manager == 'fleet_manager':
        return setup_fm_cgroups(config, host, log)
    owner, install_id, security = instance(config, host)
    boot = stopped_and_boot(config, owner, install_id, host)
    root = host.path(values['root'])
    try:
        controllers = (root / 'cgroup.controllers').read_text().split()
    except OSError:
        raise ConfigureError('This helper supports cgroups v2 only; unified cgroup.controllers was not found.') from None
    if not {'cpu', 'memory'}.issubset(controllers):
        raise ConfigureError('The cgroup root does not expose both cpu and memory controllers.')
    text = boot.read_text()
    current = shell_values(text)
    if current.get('DSS_CGROUP_ROOT', values['root']) != values['root']:
        raise ConfigureError('Existing DSS_CGROUP_ROOT conflicts with config.json; boot settings left unchanged.')
    changes = {'DSS_CGROUP_ROOT': values['root'],
               'DSS_CGROUPS': ':'.join(dict.fromkeys(current.get('DSS_CGROUPS', '').split(':') + [values['name']])).strip(':'),
               'DSS_CGROUP_CONTROLLERS': ' '.join(dict.fromkeys(current.get('DSS_CGROUP_CONTROLLERS', '').split() + ['cpu', 'memory']))}
    updated_boot = patch_shell(text, changes)
    updated_security = None
    if security.exists() or security.is_symlink():
        existing = validate_security(security, config)
        updated_security = patch_ini(existing, {'dirs': {'additional_allowed_file_dirs': str(Path(values['root']) / values['name'])}},
                                     union={('dirs', 'additional_allowed_file_dirs')})
    changed = write_atomic(boot, updated_boot)
    if updated_security is not None:
        write_atomic(security, updated_security)
    log.record('cgroups_boot_ready', boot_config=str(boot), changed=changed, mus_whitelist_updated=updated_security is not None)
    return {'status': 'cgroups_boot_ready', 'changed': changed,
            'next': 'Start DSS explicitly to initialize its delegated cgroups, then run dss_configure.py --configure-cgroups as its service account.'}


def setup_fm_cgroups(config, host, log):
    from dss_configure.host.cgroups import prepare
    values = cgroup_settings(config)
    owner, install_id, security = instance(config, host)
    ensure_stopped(config, owner, host)
    # Cgroups v2 requires MUS; validate its root-only policy before kernel writes.
    existing = validate_security(security, config)
    updated = patch_ini(existing, {'dirs': {'additional_allowed_file_dirs': str(Path(values['root']) / values['name'])}},
                        union={('dirs', 'additional_allowed_file_dirs')})
    try:
        mountinfo = host.path('/proc/self/mountinfo').read_text()
    except OSError:
        raise ConfigureError('Cannot verify the cgroup2 mount; no cgroup files changed.') from None
    result = prepare(host.path(values['root']), values['name'], owner, mountinfo)
    whitelist_changed = write_atomic(security, updated)
    log.record('cgroups_fm_ready', **result, mus_whitelist_changed=whitelist_changed)
    return {'status': 'cgroups_fm_ready', **result, 'mus_whitelist_changed': whitelist_changed,
            'persistence': 'Rerun this root helper before DSS startup after reboot. Register it in an FM After DSS install setup action; no startup hook was registered automatically.',
            'next': 'Start DSS as its service account, then run dss_configure.py --configure-cgroups. Set cgroups.memory_limit first.'}


def main(operation, command_path, argv=None, project=None, invocation=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description='Root-only ' + operation + ' preparation; DSS must already be stopped. No automatic restart.')
    parser.parse_args(argv)
    if not sys.platform.startswith('linux'):
        print('ERROR: This OS helper requires Linux.', file=sys.stderr)
        return 1
    if os.geteuid() != 0:
        print('ERROR: Root privileges are required. No configuration changes made.', file=sys.stderr)
        print('Run from an existing root session, or use su - and then run:', file=sys.stderr)
        flag = '--setup-mus-os' if operation == 'MUS' else '--setup-cgroups-os'
        print('  python3 ' + str(Path(command_path).resolve()) + ' ' + flag, file=sys.stderr)
        print('Alternatively, use sudo if your account is authorized. This helper does not configure sudo or collect passwords.', file=sys.stderr)
        print('Return to the DSS service account for dss_configure.py API commands.', file=sys.stderr)
        return 1
    log = None
    lock = None
    try:
        project = Path(project) if project is not None else project_root()
        config = load_config(project / 'config.json')
        host = Host()
        owner, install_id, security = instance(config, host)
        base = Path('/var/log/dss-configure')
        private_host_directory(base, mode=0o700)
        private_host_directory(base / install_id, mode=0o700)
        lock = os.open(str(base / install_id / '.setup.lock'), os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConfigureError('Another OS setup is already running for this installation.') from None
        log = RunLog(base / install_id, invocation if invocation is not None else argv, command_path=str(command_path), log_directory=base / install_id / 'logs')
        host.log = log
        print('Run log: ' + str(log.path), file=sys.stderr)
        log.record('target', install_id=install_id, data_dir=str(config.data_dir), dss_user=owner.pw_name, service_manager=config.service_manager)
        result = setup_mus(config, host, log) if operation == 'MUS' else setup_cgroups(config, host, log)
        log.record('result', result=result)
        print(json.dumps(result, indent=2))
        log.record('exit', status=0)
        return 0
    except (Exception, KeyboardInterrupt) as error:
        if log:
            log.failure(error, operation + ' host setup')
            log.record('exit', status=1)
        print('ERROR: ' + (str(error) if isinstance(error, ConfigureError) else error_summary(error, operation + ' host setup')), file=sys.stderr)
        return 1
    finally:
        if log:
            log.close()
        if lock is not None:
            os.close(lock)
