"""Local command execution with private transient output and no raw build dumps."""
import os
import re
from pathlib import Path
import signal
import subprocess
import tempfile

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.docker_options import redact_build_command


def command_reason(output):
    value = output.lower()
    if re.search(r'python3\.12[^\n]{0,80}(?:command not found|not found|no such file)', value):
        return 'Python 3.12 is missing in the image build. This DSS built-in runtime requires it; replace --without-py312 with --with-py312 in additional_args and retry. Python 3.10/3.11 do not replace that built-in runtime.'
    if 'permission denied' in value:
        return 'Permission denied; check Docker socket access and file permissions for the DSS account.'
    if 'cannot connect to the docker daemon' in value or 'is the docker daemon running' in value:
        return 'Docker daemon is unavailable; check its endpoint and service-account access.'
    if 'certificate verify failed' in value or 'x509:' in value:
        return 'TLS trust failed for a registry or package source; check certificate trust.'
    if 'no matching distribution' in value or 'could not find a version that satisfies' in value:
        return 'A required package/version is unavailable from the configured package repositories.'
    if 'unrecognized arguments' in value or 'invalid choice' in value:
        return 'This DSS build command rejected an option; review the installed build-base-image help.'
    if 'no space left on device' in value:
        return 'The build ran out of disk space; review storage before retrying.'
    return 'Inspect the selected definition and rerun the logged command interactively for detailed output. Raw command output was suppressed because build logs can contain credentials.'


class CommandRunner:
    def __init__(self, config, log):
        self.config = config
        self.log = log

    def run(self, args, timeout, stage):
        self.log.record('docker_command', stage=stage, command=redact_build_command(args), timeout_seconds=timeout)
        # TemporaryFile is private and removed on close; large output spills to
        # disk rather than accumulating in memory. It is never copied to logs.
        with tempfile.TemporaryFile() as output:
            process = None
            try:
                process = subprocess.Popen(args, cwd=str(self.config.data_dir), stdin=subprocess.DEVNULL,
                                           stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
                code = process.wait(timeout=timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as error:
                if process is not None:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                    except ProcessLookupError:
                        pass
                if isinstance(error, KeyboardInterrupt):
                    raise
                raise ConfigureError('Command timed out during ' + stage + '. The local build client was stopped; Docker daemon work may still continue. Inspect Docker before retrying.') from None
            except OSError as error:
                raise ConfigureError('Cannot execute ' + args[0] + ' (OS errno ' + str(error.errno) + '). Check the command and service-account permissions.') from None
            size = output.tell()
            if code == 0 and stage == 'Docker output tag discovery' and size > 65536:
                raise ConfigureError('Docker tag inventory exceeded the output limit. No output tags were removed.')
            output.seek(max(0, size - 65536))
            tail = output.read().decode('utf-8', errors='replace')
        self.log.record('docker_command_result', stage=stage, exit_status=code)
        if code:
            raise ConfigureError(stage + ' failed (exit ' + str(code) + '). ' + command_reason(tail))
        return tail
