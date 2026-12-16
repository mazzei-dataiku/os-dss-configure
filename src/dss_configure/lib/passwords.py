"""Receive or prompt for a password and persist only DSS-encrypted output."""
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import warnings

from dss_configure.lib.config import ConfigureError


def environment_password(name):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
        raise ConfigureError('--get-pass expects an exported environment variable name, not a password value.')
    value = os.environ.get(name)
    if not value:
        raise ConfigureError('The --get-pass environment variable is missing or empty: ' + name)
    return value


def prompt_encrypt_password(config, password=None):
    if password is None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                password = getpass.getpass('Connection password: ')
        except (EOFError, getpass.GetPassWarning):
            raise ConfigureError('--pass requires a terminal capable of hidden password entry.') from None
    if not password:
        raise ConfigureError('No password entered; JSON and DSS settings were left unchanged.')
    try:
        result = subprocess.run([str(config.data_dir / 'bin/dku'), 'encrypt-password', password],
                                capture_output=True, text=True, timeout=config.command_timeout,
                                cwd=str(config.data_dir), env=dict(os.environ, DKUPYTHONBIN=str(config.interpreter)))
    except (OSError, subprocess.SubprocessError):
        raise ConfigureError('DSS password encryption did not complete; no JSON saved or DSS object created.') from None
    finally:
        password = None
    if result.returncode:
        raise ConfigureError('DSS password encryption failed; credential-related output suppressed. No JSON saved or DSS object created.')
    values = [line.strip() for line in result.stdout.splitlines() if re.fullmatch(r'e:AES:[^\s]+', line.strip())]
    if len(values) != 1:
        raise ConfigureError('DSS did not return one encrypted password; output suppressed. No JSON saved or DSS object created.')
    return values[0]


def prompt_encrypt_save(config, path, body, password=None, *, section='params', field='password', identity_fields=('name',)):
    path = Path(path)
    try:
        before = path.read_bytes()
        original = json.loads(before)
        if (not isinstance(original, dict) or not isinstance(original.get(section), dict)
                or any(original.get(key) != body[key] for key in identity_fields)
                or original.get(section) != body[section]):
            raise ConfigureError('Definition JSON changed during this run; no password saved.')
    except (OSError, ValueError):
        raise ConfigureError('Cannot read the selected definition JSON; no password saved.') from None
    encrypted = prompt_encrypt_password(config, password)
    original[section][field] = encrypted
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, prefix='.password-', delete=False) as stream:
            temporary = Path(stream.name)
            os.chmod(temporary, 0o600)
            stream.write(json.dumps(original, indent=2) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        if path.read_bytes() != before:
            raise ConfigureError('Definition JSON changed during password entry; no password saved.')
        os.replace(str(temporary), str(path))
        body[section][field] = encrypted
    except OSError:
        raise ConfigureError('Cannot save encrypted password into the selected JSON; no DSS object created.') from None
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
