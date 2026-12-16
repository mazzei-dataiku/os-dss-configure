"""Surgical INI/shell edits and atomic writes with private recovery copies."""
import configparser
import os
from pathlib import Path
import re
import shlex
import stat
import tempfile
import uuid

from dss_configure.lib.config import ConfigureError


def read_ini(text):
    parser = configparser.ConfigParser(interpolation=None, strict=True, delimiters=('=',))
    try:
        parser.read_string(text)
    except configparser.Error:
        raise ConfigureError('Existing INI configuration is ambiguous or invalid; left unchanged.') from None
    return parser


def split_list(value):
    return [item.strip() for item in re.split(r'[;\n]', value) if item.strip()]


def patch_ini(text, changes, union=()):
    parser = read_ini(text)
    lines = text.splitlines(keepends=True)
    for section, requested in changes.items():
        for key, wanted in requested.items():
            wanted = str(wanted)
            if (section, key) in union:
                current = split_list(parser.get(section, key, fallback=''))
                wanted = ';'.join(dict.fromkeys(current + split_list(wanted)))
            # Reparse after each edit; never rewrite unrelated sections/comments.
            if parser.has_option(section, key) and parser.get(section, key) == wanted:
                continue
            start = next((i for i, line in enumerate(lines) if re.fullmatch(r'\s*\[' + re.escape(section) + r'\]\s*', line)), None)
            if start is None:
                if lines and not lines[-1].endswith('\n'):
                    lines[-1] += '\n'
                lines += ['\n[' + section + ']\n', key + ' = ' + wanted + '\n']
            else:
                end = next((i for i in range(start + 1, len(lines)) if re.match(r'\s*\[', lines[i])), len(lines))
                index = next((i for i in range(start + 1, end) if re.match(r'\s*' + re.escape(key) + r'\s*=', lines[i], re.I)), None)
                if index is None:
                    if end and not lines[end - 1].endswith('\n'):
                        lines[end - 1] += '\n'
                    lines.insert(end, key + ' = ' + wanted + '\n')
                else:
                    last = index + 1
                    while last < end and re.match(r'^\s+\S', lines[last]) and not re.match(r'\s*[#;]|\s*[^=\s]+\s*=', lines[last]):
                        last += 1
                    lines[index:last] = [key + ' = ' + wanted + '\n']
            parser = read_ini(''.join(lines))
    return ''.join(lines)


def shell_values(text):
    values = {}
    for line in text.splitlines():
        match = re.match(r'^\s*(DSS_[A-Z_]+)\s*=\s*(.*?)\s*$', line)
        if match and match[1] in {'DSS_DATADIR', 'DSS_USER', 'DSS_CGROUP_ROOT', 'DSS_CGROUPS', 'DSS_CGROUP_CONTROLLERS'}:
            if match[1] in values:
                raise ConfigureError('Duplicate DSS boot setting; resolve it before setup.')
            try:
                parts = shlex.split(match[2], comments=True)
            except ValueError:
                raise ConfigureError('Invalid DSS boot configuration.') from None
            if not parts:
                parts = ['']
            if len(parts) != 1 or any(c in parts[0] for c in '$`\n\r'):
                raise ConfigureError('DSS boot settings must use literal values; resolve shell expressions before setup.')
            values[match[1]] = parts[0]
    return values


def patch_shell(text, changes):
    shell_values(text)
    lines = text.splitlines(keepends=True)
    for key, value in changes.items():
        replacement = key + '=' + shlex.quote(value) + '\n'
        index = next((i for i, line in enumerate(lines) if re.match(r'^\s*' + re.escape(key) + r'\s*=', line)), None)
        if index is None:
            if lines and not lines[-1].endswith('\n'):
                lines[-1] += '\n'
            lines.append(replacement)
        elif shell_values(''.join(lines)).get(key) != value:
            lines[index] = replacement
    return ''.join(lines)


def regular_file(path, root_owned=False):
    path = Path(path)
    if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
        raise ConfigureError('Refusing a symlinked system configuration path.')
    if not path.exists():
        raise ConfigureError('Required configuration file is missing: ' + str(path))
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or (root_owned and (info.st_uid != 0 or info.st_mode & 0o022)):
        raise ConfigureError('System configuration must be a root-owned regular file, not writable by group/others.')
    return info


def backup_file(path):
    path = Path(path)
    regular_file(path)
    backup = path.with_name(path.name + '.dss-configure-backup-' + uuid.uuid4().hex)
    fd = os.open(str(backup), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as output:
        output.write(path.read_bytes())
        output.flush()
        os.fsync(output.fileno())
    return backup


def write_atomic(path, text, backup=True, *, expected=None):
    path = Path(path)
    info = regular_file(path)
    before = path.read_text()
    if expected is not None and before != expected:
        raise ConfigureError('Configuration changed concurrently; no replacement made.')
    if before == text:
        return False
    if backup:
        backup_file(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode))
            if os.geteuid() == 0:
                os.fchown(stream.fileno(), info.st_uid, info.st_gid)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if path.read_text() != before:
            raise ConfigureError('Configuration changed concurrently; no replacement made.')
        os.replace(str(temporary), str(path))
        if path.read_text() != text:
            raise ConfigureError('Configuration read-back did not match; inspect the recovery copy.')
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return True


def restore_snapshot(path, text, info):
    """Restore pre-installer policy, including when its file was removed."""
    path = Path(path)
    if path.exists() or path.is_symlink():
        write_atomic(path, text, backup=False)
        return
    if path.parent.resolve() != path.parent.absolute() or not path.parent.is_dir():
        raise ConfigureError('Cannot restore security policy through a missing or symlinked parent; use the recovery copy.')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode))
            if os.geteuid() == 0:
                os.fchown(stream.fileno(), info.st_uid, info.st_gid)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        # Publish only if the installer left the target missing.
        os.link(str(temporary), str(path))
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
