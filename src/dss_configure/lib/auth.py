"""One temporary administrator key per invocation; no credential cache."""
import json
import os
import subprocess
from contextlib import contextmanager

from dss_configure.lib.config import ConfigureError


def run_dsscli(config, arguments):
    env = dict(os.environ, DKUPYTHONBIN=str(config.interpreter))
    try:
        result = subprocess.run([str(config.data_dir / "bin/dsscli"), *arguments],
                                capture_output=True, text=True, env=env, timeout=config.command_timeout)
    except (OSError, subprocess.SubprocessError):
        raise ConfigureError("dsscli did not complete. No automatic retry was attempted; inspect DSS for a possible leftover Command Line Configure key.") from None
    if result.returncode:
        raise ConfigureError("dsscli operation failed (exit {}). Credential output was suppressed.".format(result.returncode))
    return result.stdout


def parse_key(output):
    # Normally logs are on stderr. Also tolerate complete log lines before JSON.
    decoder = json.JSONDecoder()
    for offset in [0] + [i + 1 for i, char in enumerate(output) if char == "\n"]:
        try:
            value, end = decoder.raw_decode(output[offset:].lstrip())
        except ValueError:
            continue
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if isinstance(value, dict) and isinstance(value.get("id"), str) and value["id"]:
            return value
    raise ConfigureError("dsscli returned no identifiable key. Output suppressed; inspect DSS for a leftover Command Line Configure key before retrying.")


@contextmanager
def temporary_admin_key(config, on_event=None):
    output = run_dsscli(config, ["api-key-create", "--output", "json", "--no-header",
                              "--label", "Command Line Configure", "--admin", "true",
                              "--description", "API Admin key to configure Dataiku from command line"])
    key = parse_key(output)
    del output
    operation_failed = False
    try:
        if not isinstance(key.get("key"), str) or not key["key"]:
            raise ConfigureError("Created key has no usable credential; cleanup will be attempted.")
        if on_event:
            on_event("key_created")
        yield key["key"]
    except BaseException:
        operation_failed = True
        raise
    finally:
        try:
            run_dsscli(config, ["api-key-delete", key["id"]])
        except ConfigureError:
            if on_event:
                on_event("key_cleanup_failed", key_id=key["id"])
            message = "Temporary API key cleanup failed. Revoke key ID {} in DSS before continuing.".format(key["id"])
            if operation_failed:
                import sys
                print("ERROR: " + message, file=sys.stderr)
            else:
                raise ConfigureError(message) from None
        else:
            if on_event:
                on_event("key_deleted")
        finally:
            key.clear()
