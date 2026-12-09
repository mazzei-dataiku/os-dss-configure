"""Load machine-specific settings without storing credentials."""
import json
from dataclasses import dataclass
from pathlib import Path


class ConfigureError(Exception):
    """An operator-facing error whose message contains no credentials."""


@dataclass(frozen=True)
class Config:
    data_dir: Path
    install_dir: object = None
    python: object = None
    port: int = 11000
    host: str = "localhost"
    scheme: str = "http"
    ca_bundle: object = None
    python_paths: tuple = ()
    command_timeout: int = 60
    dss_user: object = None
    service_name: str = "dataiku"
    mus: object = None
    cgroups: object = None
    service_manager: str = "systemd"
    docker: object = None

    @property
    def interpreter(self):
        return self.python or self.data_dir / "bin/python"

    @property
    def url(self):
        return "{}://{}:{}".format(self.scheme, self.host, self.port)


def load_config(path):
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        raise ConfigureError("Cannot read configuration JSON. Run dss_configure.py --setup or copy examples/config.example.json to config.json and edit it.") from None
    return config_from_dict(raw)


def config_from_dict(raw):
    """Validate configuration values without bootstrapping or contacting DSS."""
    if not isinstance(raw, dict):
        raise ConfigureError("Configuration must be a JSON object.")
    allowed = {"data_dir", "install_dir", "python", "port", "host", "scheme", "ca_bundle", "python_paths", "command_timeout", "dss_user", "service_name", "service_manager", "mus", "cgroups", "docker"}
    if set(raw) - allowed:
        raise ConfigureError("Configuration contains unrecognized fields.")
    def directory(key, required=False):
        value = raw.get(key)
        if value is None and not required:
            return None
        if not isinstance(value, str) or not value or not Path(value).is_absolute():
            raise ConfigureError(key + " must be an absolute path.")
        return Path(value)
    port = raw.get("port", 11000)
    timeout = raw.get("command_timeout", 60)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ConfigureError("port must be an integer between 1 and 65535.")
    if type(timeout) is not int or timeout <= 0:
        raise ConfigureError("command_timeout must be a positive integer.")
    host = raw.get("host", "localhost")
    if host not in ("localhost", "127.0.0.1"):
        raise ConfigureError("This initial version connects locally; host must be localhost or 127.0.0.1.")
    if raw.get("scheme", "http") not in ("http", "https"):
        raise ConfigureError("scheme must be http or https.")
    paths = raw.get("python_paths", [])
    if not isinstance(paths, list) or any(not isinstance(p, str) or not Path(p).is_absolute() for p in paths):
        raise ConfigureError("python_paths must be a list of absolute paths.")
    config = Config(directory("data_dir", True), directory("install_dir"), directory("python"),
                  port, host, raw.get("scheme", "http"), directory("ca_bundle"), tuple(paths), timeout, raw.get("dss_user"), raw.get("service_name", "dataiku"),
                  raw.get("mus"), raw.get("cgroups"), raw.get("service_manager", "systemd"), raw.get("docker"))
    from dss_configure.lib.security_config import unix_name, mus_settings, cgroup_settings
    if config.dss_user is not None and not unix_name(config.dss_user):
        raise ConfigureError('dss_user must be a UNIX account name.')
    if config.service_manager not in ("systemd", "fleet_manager"):
        raise ConfigureError("service_manager must be systemd or fleet_manager.")
    if not unix_name(config.service_name):
        raise ConfigureError('service_name must be a systemd unit base name.')
    if config.mus is not None:
        mus_settings(config)
    if config.cgroups is not None:
        cgroup_settings(config)
    if config.docker is not None:
        from dss_configure.lib.docker_config import docker_settings
        docker_settings(config)
    return config
