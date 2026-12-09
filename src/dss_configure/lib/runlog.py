"""Private JSON-lines logs: no credential responses or exception bodies."""
import json
import os
import re
import stat
import sys
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.runtime import prepare_runtime, private_directory


SENSITIVE = re.compile(r'password|passphrase|secret|token|apikey|accesskey|privatekey|authorization|credential', re.I)
KEY_VALUE = re.compile(r'\bdkuap(?:s)?-[A-Za-z0-9_-]+')


def redact(value):
    if isinstance(value, dict):
        return {k: '[REDACTED]' if k.lower() == 'key' or SENSITIVE.search(k.replace('_', '').replace('-', '')) else redact(v)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return KEY_VALUE.sub('[REDACTED]', value)
    return value


class RunLog:
    def __init__(self, root, argv, command_path=None, log_directory=None):
        if log_directory is None:
            base, _, _ = prepare_runtime(root)
            folder = private_directory(base / 'logs')
        else:
            folder = private_directory(log_directory)
        # Retain one log through bootstrap's interpreter re-exec.
        name = os.environ.get('DSS_CONFIGURE_LOG_NAME', '')
        if not re.fullmatch(r'run-\d{8}T\d{6}Z-[a-f0-9]{32}\.log', name):
            name = 'run-{}-{}.log'.format(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'), uuid.uuid4().hex)
        self.path = folder / name
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0)
        fd = os.open(str(self.path), flags, 0o600)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise OSError('Run log must be a regular file')
        os.fchmod(fd, 0o600)
        self.stream = os.fdopen(fd, 'a', encoding='utf-8')
        os.environ['DSS_CONFIGURE_LOG_NAME'] = name
        self.record('invocation', command=[sys.executable, str(command_path or (Path(root) / 'dss_configure.py')), *argv], working_directory=os.getcwd())

    def record(self, event, **details):
        entry = {'time': datetime.now(timezone.utc).isoformat(), 'event': event, **details}
        self.stream.write(json.dumps(redact(entry), default=str) + '\n')
        self.stream.flush()

    def failure(self, error, stage):
        # Frame metadata only: source lines, locals, request bodies and exception
        # messages can contain credentials, so never format a full traceback.
        frames = [{'file': frame.filename, 'line': frame.lineno, 'function': frame.name}
                  for frame in traceback.extract_tb(error.__traceback__)]
        self.record('error', stage=stage, error_type=type(error).__name__, frames=frames)

    def close(self):
        self.stream.close()


def error_summary(error, stage):
    kind = type(error).__name__
    detail = ''
    response = getattr(error, 'response', None)
    status = getattr(response, 'status_code', None)
    if type(status) is int:
        detail = ' (HTTP {})'.format(status)
    elif isinstance(error, OSError) and type(error.errno) is int:
        detail = ' (OS errno {})'.format(error.errno)
    elif isinstance(error, (AttributeError, ImportError)):
        name = getattr(error, 'name', None)
        if isinstance(name, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.]{0,100}', name):
            detail = " (name: {})".format(name)
    return '{} failed: {}{}. See this run\'s log for the code location.'.format(stage, kind, detail)
