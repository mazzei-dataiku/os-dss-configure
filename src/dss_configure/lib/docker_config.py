"""Typed Docker build defaults; no arbitrary shell arguments or cleanup options."""
import re
from pathlib import Path

from dss_configure.lib.config import ConfigureError

DEFAULTS = {'distribution': 'almalinux9', 'builder': 'DOCKER', 'source': 'build',
            'archive_variant': 'r4-py3.12', 'download_dir': None,
            'build_timeout': 7200, 'download_timeout': 120}
OVERRIDES = {'distribution', 'builder', 'source', 'archive_variant'}
TYPES = {'container-exec', 'spark', 'api-deployer', 'cde'}


def docker_settings(config, overrides=None):
    if config.docker is None:
        raise ConfigureError('Add the docker section to config.json using dss_configure.py --setup before building images.')
    if not isinstance(config.docker, dict) or set(config.docker) - set(DEFAULTS):
        raise ConfigureError('docker must be an object containing only supported build settings.')
    values = {**DEFAULTS, **config.docker, **(overrides or {})}
    if values['source'] not in ('build', 'cdn'):
        raise ConfigureError('docker.source must be build (stock registry base) or cdn (prebuilt Dataiku archive).')
    if values['builder'] != 'DOCKER':
        raise ConfigureError('This image-build command currently supports builder DOCKER only.')
    if not isinstance(values['distribution'], str) or not re.fullmatch(r'[a-z][a-z0-9]{1,30}', values['distribution']):
        raise ConfigureError('docker.distribution must be a DSS distribution identifier such as almalinux9.')
    if not isinstance(values['archive_variant'], str) or not re.fullmatch(r'r[1-9][0-9]*-py[0-9]+(?:\.[0-9]+)*', values['archive_variant']):
        raise ConfigureError('docker.archive_variant must be a published Dataiku variant such as r4-py3.12.')
    for key in ('build_timeout', 'download_timeout'):
        if type(values[key]) is not int or values[key] <= 0:
            raise ConfigureError('docker.' + key + ' must be a positive integer in seconds.')
    directory = values['download_dir']
    if directory is not None and (not isinstance(directory, str) or not Path(directory).is_absolute() or directory == '/' or '..' in Path(directory).parts):
        raise ConfigureError('docker.download_dir must be null or an absolute non-root cache directory.')
    return values


def expand_tag(template, version, install_id):
    value = template.replace('${dss_version}', version).replace('${install_id_lower}', install_id.lower()).replace('${install_id}', install_id)
    # Require an explicit tag; prohibit shell syntax, URLs and credential-bearing refs.
    if not re.fullmatch(r'[a-z0-9][a-z0-9._/:-]*:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', value):
        raise ConfigureError('Image tag must be a Docker repository:tag using only supported dss_version/install_id/install_id_lower placeholders.')
    return value
