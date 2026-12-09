"""Update one general-settings section with a private backup and read-back."""
from copy import deepcopy
import json
import os
from pathlib import Path
import uuid

from dss_configure.lib.config import ConfigureError


def private_backup(config, section, current):
    directory = config.data_dir
    for part in ('local', 'dss_configure', 'backups'):
        directory = directory / part
        if directory.is_symlink():
            raise ConfigureError('Refusing a symlinked settings backup directory.')
        directory.mkdir(mode=0o700, exist_ok=True)
        if not directory.is_dir() or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o022:
            raise ConfigureError('Settings backup directory must be owned by the DSS account and not writable by others.')
    path = directory / (section + '-' + uuid.uuid4().hex + '.json')
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as output:
        json.dump(current, output, indent=2)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    return str(path)


def contains(actual, desired):
    if isinstance(desired, dict):
        return isinstance(actual, dict) and all(key in actual and contains(actual[key], value) for key, value in desired.items())
    if isinstance(desired, list):
        return isinstance(actual, list) and len(actual) == len(desired) and all(contains(a, d) for a, d in zip(actual, desired))
    return actual == desired


def update_section(client, config, section, transform):
    settings = client.get_general_settings()
    current = deepcopy(settings.get_raw().get(section, {}))
    desired = transform(deepcopy(current))
    if current == desired:
        return {'status': 'unchanged', 'section': section}
    fresh = client.get_general_settings()
    if fresh.get_raw().get(section, {}) != current:
        raise ConfigureError('DSS security/resource settings changed concurrently; no settings saved. Retry after reviewing the current state.')
    backup = private_backup(config, section, current)
    fresh.get_raw()[section] = desired
    try:
        fresh.save()
        actual = client.get_general_settings().get_raw().get(section, {})
        if not contains(actual, desired):
            raise ValueError()
    except Exception:
        raise ConfigureError('DSS settings save/read-back failed or is uncertain. Inspect DSS before retrying. Recovery copy: ' + backup) from None
    return {'status': 'configured', 'section': section, 'backup': backup}
