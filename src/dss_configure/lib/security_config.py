"""Validation and defaults for explicitly requested MUS/cgroup operations."""
import re

from dss_configure.lib.config import ConfigureError


MUS_DEFAULTS = {
    'allowed_user_groups': ['dss_users'], 'auto_create_users': True,
    'user_mapping': 'preserve',
    'auto_created_users_prefix': 'dssuser_', 'auto_created_users_group': 'dss_users',
    'auto_created_users_home_base': '/data/home', 'auto_created_users_link_home_dir': '/home',
    'auto_created_users_min_uid': 10000,
    'additional_allowed_file_dirs': ['/sys/fs/cgroup/DSS'],
}
CGROUP_DEFAULTS = {'root': '/sys/fs/cgroup', 'name': 'DSS', 'memory_limit': None}


def unix_name(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_.-]{0,63}', value))


def safe_path(value):
    return (isinstance(value, str) and value.startswith('/') and value != '/'
            and all(part not in ('.', '..') for part in value.split('/'))
            and not any(c in value for c in '\n\r;\x00\"\'`$'))


def mus_settings(config):
    from copy import deepcopy
    if config.mus is None:
        raise ConfigureError('Add a mus section to config.json before MUS setup.')
    if not isinstance(config.mus, dict) or set(config.mus) - set(MUS_DEFAULTS):
        raise ConfigureError('mus has unrecognized settings or is not an object.')
    values = {**deepcopy(MUS_DEFAULTS), **config.mus}
    if values['user_mapping'] not in ('preserve', 'prefix'):
        raise ConfigureError('mus.user_mapping must be preserve or prefix.')
    groups = values['allowed_user_groups']
    if not isinstance(groups, list) or not groups or any(not unix_name(g) for g in groups):
        raise ConfigureError('mus.allowed_user_groups must contain UNIX group names.')
    for key in ['auto_created_users_prefix', 'auto_created_users_group']:
        if not unix_name(values[key]):
            raise ConfigureError('Invalid MUS UNIX name/prefix.')
    if type(values['auto_create_users']) is not bool:
        raise ConfigureError('mus.auto_create_users must be true or false.')
    if type(values['auto_created_users_min_uid']) is not int or values['auto_created_users_min_uid'] < 1000:
        raise ConfigureError('mus.auto_created_users_min_uid must be an integer of at least 1000.')
    for key in ['auto_created_users_home_base', 'auto_created_users_link_home_dir']:
        if not safe_path(values[key]):
            raise ConfigureError('MUS home paths must be absolute, non-root paths without INI/shell delimiters.')
    dirs = values['additional_allowed_file_dirs']
    if not isinstance(dirs, list) or any(not safe_path(p) for p in dirs):
        raise ConfigureError('mus.additional_allowed_file_dirs must be a list of absolute directories.')
    if values['auto_create_users'] and values['auto_created_users_group'] not in groups:
        raise ConfigureError('The auto-created UNIX group must also be in mus.allowed_user_groups.')
    return values


def cgroup_settings(config, require_limit=False):
    if config.cgroups is None:
        raise ConfigureError('Add a cgroups section to config.json before configuring resource control.')
    if not isinstance(config.cgroups, dict) or set(config.cgroups) - set(CGROUP_DEFAULTS):
        raise ConfigureError('cgroups has unrecognized settings or is not an object.')
    values = {**CGROUP_DEFAULTS, **config.cgroups}
    if not safe_path(values['root']) or not re.fullmatch(r'/[A-Za-z0-9_./-]+', values['root']):
        raise ConfigureError('Invalid cgroups.root directory.')
    if not unix_name(values['name']):
        raise ConfigureError('cgroups.name must be a single directory name.')
    if values['memory_limit'] is not None or require_limit:
        memory_bytes(values['memory_limit'])
    return values


def memory_bytes(value):
    match = re.fullmatch(r'([1-9][0-9]*)([kmgt]?)', value.lower()) if isinstance(value, str) else None
    if not match:
        raise ConfigureError('Set cgroups.memory_limit to a positive byte count or size such as 10g; no automatic memory budget is chosen.')
    return int(match[1]) * 1024 ** ('kmgt'.index(match[2]) + 1 if match[2] else 0)
