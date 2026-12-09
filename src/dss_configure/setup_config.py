#!/usr/bin/env python3
"""Interactively maintain local config.json without contacting DSS."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid

from dss_configure.paths import project_root
from dss_configure.lib.config import ConfigureError, config_from_dict

MISSING = object()


def read_object(path):
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        raise ConfigureError('Cannot read valid JSON from ' + path.name + '; existing files were left unchanged.') from None
    if not isinstance(value, dict):
        raise ConfigureError(path.name + ' must contain a JSON object.')
    return value


def parse_answer(answer, example):
    if answer == 'null':
        return None
    if isinstance(example, bool):
        if answer.lower() in ('yes', 'true', 'y'):
            return True
        if answer.lower() in ('no', 'false', 'n'):
            return False
        raise ValueError('Enter yes/no or true/false.')
    if isinstance(example, (int, float)) and not isinstance(example, bool):
        value = json.loads(answer)
        if type(value) is not type(example):
            raise ValueError('Enter a JSON ' + type(example).__name__ + '.')
        return value
    if isinstance(example, list):
        value = json.loads(answer)
        if not isinstance(value, list):
            raise ValueError('Enter a JSON array, such as ["dss_users"].')
        return value
    # Null templates (for example the memory budget) also accept plain strings.
    if answer.startswith('"'):
        value = json.loads(answer)
        if not isinstance(value, str):
            raise ValueError('Enter a string or null.')
        return value
    return answer


def walk(example, current, ask, say, prefix=''):
    result = deepcopy(current)
    for key, suggestion in example.items():
        name = prefix + key
        value = result.get(key, MISSING)
        if isinstance(suggestion, dict):
            if value is not MISSING and not isinstance(value, dict):
                raise ConfigureError(name + ' must be an object; correct it manually before using this helper.')
            say('\n[' + name + (' — NEW section' if value is MISSING else '') + ']')
            result[key] = walk(suggestion, {} if value is MISSING else value, ask, say, name + '.')
            continue
        default = suggestion if value is MISSING else value
        origin = 'NEW; example' if value is MISSING else 'current'
        if name == 'docker.source':
            say('build uses the stock distribution registry base; cdn downloads/loads a prebuilt Dataiku base and uses it. An R-containing CDN archive cannot provide a no-R image.')
        if name == 'docker.download_dir':
            say('null uses data_dir/local/dss_configure/docker/downloads.')
        if name == 'mus.user_mapping':
            say('preserve keeps existing user rules; prefix puts (.*) -> auto_created_users_prefix + $1 first for all projects, shadowing later user rules.')
        if name == 'service_manager':
            say('Use systemd for standalone DSS, or fleet_manager to leave lifecycle management to FM (no systemctl checks).')
        if name == 'cgroups.memory_limit':
            say('Choose a workload memory budget (e.g. 10g); null leaves it unset and blocks cgroups API configuration.')
        while True:
            answer = ask(name + ' [' + origin + ': ' + json.dumps(default) + '] (Enter keeps): ').strip()
            if not answer:
                result[key] = deepcopy(default)
                break
            try:
                result[key] = parse_answer(answer, suggestion)
                break
            except (ValueError, TypeError):
                say('Invalid value. Use a number for numeric fields, yes/no for booleans, or a JSON array for lists.')
    return result


def changed_fields(before, after, prefix=''):
    changed = []
    for key, value in after.items():
        name = prefix + key
        previous = before.get(key, MISSING)
        if isinstance(value, dict):
            changed.extend(changed_fields(previous if isinstance(previous, dict) else {}, value, name + '.'))
        elif previous is MISSING or previous != value:
            changed.append(name + (' (new)' if previous is MISSING else ' (updated)'))
    return changed


def save_config(path, data, original):
    if path.is_symlink():
        raise ConfigureError('Refusing to replace a symlinked config.json.')
    if (path.read_bytes() if path.exists() else None) != original:
        raise ConfigureError('config.json changed during this session; no changes saved. Run setup again.')
    temporary = None
    backup = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            os.fchmod(stream.fileno(), 0o600)
            json.dump(data, stream, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        if original is not None:
            backup = path.with_name('config.json.backup-' + uuid.uuid4().hex)
            fd = os.open(str(backup), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
        if path.is_symlink() or (path.read_bytes() if path.exists() else None) != original:
            raise ConfigureError('config.json changed during saving; no replacement made.')
        os.replace(str(temporary), str(path))
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return backup


def configure(project, ask=input, say=print):
    path = Path(project) / 'config.json'
    if path.is_symlink():
        raise ConfigureError('Refusing to edit a symlinked config.json.')
    original = path.read_bytes() if path.exists() else None
    current = read_object(path) if original is not None else {}
    example = read_object(Path(project) / 'examples/config.example.json')
    say('Review config.json. Enter keeps the displayed value. New fields use the example suggestion.')
    say('Lists use JSON arrays; booleans accept yes/no. Ctrl-C cancels without saving. No DSS calls are made.')
    desired = current
    while True:
        desired = walk(example, desired, ask, say)
        try:
            config_from_dict(desired)
            break
        except ConfigureError as error:
            say('Configuration validation failed: ' + str(error))
            if ask('Review values again? [y/N]: ').strip().lower() not in ('y', 'yes'):
                say('No changes saved.')
                return 0
    changes = changed_fields(current, desired)
    if not changes and original is not None:
        say('Configuration is already up to date; no file changed.')
        return 0
    say('\nChanges:\n' + '\n'.join('  ' + name for name in changes))
    if ask('Save config.json? [y/N]: ').strip().lower() not in ('y', 'yes'):
        say('No changes saved.')
        return 0
    backup = save_config(path, desired, original)
    say('Saved config.json with private permissions (0600).')
    if backup:
        say('Previous configuration: ' + str(backup))
    if desired.get('cgroups', {}).get('memory_limit') is None:
        say('Reminder: set cgroups.memory_limit before running --configure-cgroups.')
    say('Next: python3 dss_configure.py --test')
    return 0


def main(argv=None, project=None):
    parser = argparse.ArgumentParser(description='Review and update local config.json using examples/config.example.json; no DSS connection required.')
    parser.parse_args(argv)
    try:
        return configure(Path(project) if project is not None else project_root())
    except (KeyboardInterrupt, EOFError):
        print('\nCancelled; no pending configuration changes saved.', file=sys.stderr)
        return 1
    except ConfigureError as error:
        print('ERROR: ' + str(error), file=sys.stderr)
        return 1
    except OSError:
        print('ERROR: Cannot read/write local configuration; check ownership and permissions.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
