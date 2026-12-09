"""Select DSS Python and load libraries from the active installation."""
import json
import os
import pwd
import subprocess
import sys
from pathlib import Path

from dss_configure.lib.config import ConfigureError
from dss_configure.paths import project_root


def bootstrap(config):
    data = config.data_dir
    if not data.is_dir():
        raise ConfigureError("Configured DSS data directory does not exist.")
    if data.stat().st_uid != os.getuid():
        raise ConfigureError("Run as the Linux account that owns the DSS data directory.")
    if config.dss_user and pwd.getpwuid(os.getuid()).pw_name != config.dss_user:
        raise ConfigureError("Run as the configured dss_user Linux account.")
    interpreter = config.interpreter
    if not interpreter.is_file() or not os.access(interpreter, os.X_OK):
        raise ConfigureError("DSS Python is not executable; check data_dir or the python override.")
    # A wrapper may resolve to a shell script, so use a marker to avoid re-exec loops.
    marker = str(interpreter)
    if os.environ.get("DSS_CONFIGURE_PYTHON") != marker and Path(sys.executable).resolve() != interpreter.resolve():
        env = dict(os.environ, DSS_CONFIGURE_PYTHON=marker)
        if sys.flags.dont_write_bytecode:
            env["PYTHONDONTWRITEBYTECODE"] = "1"
        os.execve(str(interpreter), [str(interpreter), str(project_root() / "dss_configure.py"), *sys.argv[1:]], env)
    try:
        version = json.loads((data / "dss-version.json").read_text())["product_version"]
        if not isinstance(version, str) or not version:
            raise ValueError()
    except (OSError, ValueError, KeyError, TypeError):
        raise ConfigureError("Cannot read product_version from dss-version.json.") from None
    install = config.install_dir
    if install is None:
        try:
            result = subprocess.run(
                ["bash", "-c", 'source "$1/bin/env-default.sh" >/dev/null && printf "%s" "$DKUINSTALLDIR"', "_", str(data)],
                capture_output=True, text=True, timeout=config.command_timeout, check=True)
            install = Path(result.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            raise ConfigureError("Cannot discover DKUINSTALLDIR; check env-default.sh or set install_dir.") from None
        if not install.is_absolute():
            raise ConfigureError("DSS installation discovery returned an invalid path.")
    paths = [data / "lib/python", install / "python"] + [Path(p) for p in config.python_paths]
    if any(not p.is_dir() for p in paths):
        raise ConfigureError("A configured DSS Python library directory does not exist.")
    library_paths = list(dict.fromkeys(str(p) for p in paths))
    sys.path[:0] = library_paths
    os.environ["PYTHONPATH"] = os.pathsep.join(library_paths)
    if config.ca_bundle:
        if not config.ca_bundle.is_file():
            raise ConfigureError("Configured ca_bundle does not exist.")
        os.environ["REQUESTS_CA_BUNDLE"] = str(config.ca_bundle)
    try:
        import dataikuapi
    except ImportError:
        raise ConfigureError("Cannot import DSS dataikuapi; check interpreter and library paths.") from None
    return {"version": version, "install_dir": str(install)}
