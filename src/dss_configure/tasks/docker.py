"""Build one named DSS base image locally; never prune, remove, push, or use API keys."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.definitions import definition_file, read_definition
from dss_configure.lib.docker_archive import obtain_archive, download
from dss_configure.lib.docker_config import docker_settings, expand_tag, OVERRIDES, TYPES
from dss_configure.lib.docker_host import CommandRunner
from dss_configure.lib.docker_options import GPU_FIELDS, build_options, validate_capabilities, validate_input_files
from dss_configure.lib.hostfiles import read_ini

FIELDS = {'type', 'with_r', 'tag', 'additional_args'} | OVERRIDES | GPU_FIELDS


def load_image(selector, root):
    body = read_definition(selector, root)
    if not isinstance(body, dict) or set(body) - FIELDS:
        raise ConfigureError('Docker definition must contain type, with_r, tag, and only supported GPU/additional_args or source/distribution/builder/archive_variant options.')
    if body.get('type') not in TYPES:
        raise ConfigureError('Docker type must be container-exec, spark, api-deployer, or cde.')
    if type(body.get('with_r')) is not bool:
        raise ConfigureError('Docker definition requires an explicit with_r boolean.')
    if not isinstance(body.get('tag'), str) or not body['tag']:
        raise ConfigureError('Docker definition requires a distinct explicit image tag.')
    build_options(body)
    return body


def private_directory(path):
    path = Path(path)
    if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
        raise ConfigureError('Refusing a symlinked Docker work/cache directory.')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    if not path.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ConfigureError('Docker work/cache directory must belong to the DSS account and not be writable by others.')
    return path


@contextmanager
def locked(directory, name):
    fd = os.open(str(directory / name), os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ConfigureError('Docker lock must be a private regular file owned by the DSS account.')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConfigureError('Another Docker build/cache operation is using this lock; retry after it finishes.') from None
        yield
    finally:
        os.close(fd)


def installation(config, runtime):
    version = runtime.get('version')
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:[-_.][A-Za-z0-9_.-]+)?', version):
        raise ConfigureError('Installed DSS version cannot safely be used in an image tag/archive path.')
    try:
        ini = read_ini((config.data_dir / 'install.ini').read_text())
        ids = {ini.get(section, 'installid') for section in ini.sections() if ini.has_option(section, 'installid')}
    except OSError:
        raise ConfigureError('Cannot read installation ID from install.ini.') from None
    if len(ids) != 1 or not re.fullmatch(r'[A-Za-z0-9_-]+', next(iter(ids), '')):
        raise ConfigureError('Cannot uniquely identify this DSS installation for Docker tagging.')
    return version, next(iter(ids))


def prevent_tag_collision(selector, root, tag, version, install_id):
    selected = definition_file(selector, root)
    for path in [*Path(root).glob('*.json'), *(Path(root) / 'local').glob('*.json')]:
        if path.resolve() == selected:
            continue
        try:
            candidate = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(candidate, dict) and isinstance(candidate.get('tag'), str):
            try:
                other = expand_tag(candidate['tag'], version, install_id)
            except ConfigureError:
                continue
            if other == tag:
                raise ConfigureError('Another Docker definition targets the same expanded tag. Give each image variant a distinct tag before building.')


def json_output(output, stage):
    # CLI warnings may precede the one-line --format JSON output.
    for line in output.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ConfigureError('Cannot parse Docker JSON output during ' + stage + '; no unverified success was reported.')


def image_info(runner, config, tag, architecture):
    image_format = '{"Id":{{json .Id}},"Os":{{json .Os}},"Architecture":{{json .Architecture}},"RepoTags":{{json .RepoTags}}}'
    data = json_output(runner.run(['docker', 'image', 'inspect', '--format', image_format, tag],
                                  config.command_timeout, 'image verification'), 'image verification')
    if not isinstance(data.get('Id'), str) or not re.fullmatch(r'sha256:[a-f0-9]{64}', data['Id']):
        raise ConfigureError('Docker image inspection returned no valid image ID.')
    if data.get('Os') != 'linux' or data.get('Architecture') != architecture:
        raise ConfigureError('Built/loaded image architecture does not match the Docker server.')
    if tag not in data.get('RepoTags', []):
        raise ConfigureError('Docker did not confirm the requested output tag.')
    return data['Id']


def validate_account(config):
    if not sys.platform.startswith('linux') or os.getuid() == 0:
        raise ConfigureError('Run image builds as the non-root DSS data-directory owner on Linux.')
    if config.data_dir.stat().st_uid != os.getuid():
        raise ConfigureError('Run image builds as the owner of data_dir.')


def build_base_image(config, selector, body, root, runtime, log, runner=None, fetch=download):
    validate_account(config)
    values = docker_settings(config, {key: body[key] for key in OVERRIDES if key in body})
    if values['source'] == 'cdn' and not body['with_r']:
        raise ConfigureError('The supported CDN archive variants contain R. Use source build for a genuinely separate no-R image; --without-r is not treated as removing R from a prebuilt base.')
    option_args, option_flags, option_groups = build_options(body, values['source'])
    validate_input_files(option_groups)
    version, install_id = installation(config, runtime)
    tag = expand_tag(body['tag'], version, install_id)
    prevent_tag_collision(selector, root, tag, version, install_id)
    dssadmin = str(config.data_dir / 'bin/dssadmin')
    runner = runner or CommandRunner(config, log)
    r_flag = '--with-r' if body['with_r'] else '--without-r'
    command = [dssadmin, 'build-base-image', '--type', body['type']]
    if values['source'] == 'build':
        command += ['--distrib', values['distribution']]
    command += ['--mode', 'use' if values['source'] == 'cdn' else 'build',
                '--builder-type', values['builder'], '--tag', tag, r_flag, *option_args]
    work = private_directory(config.data_dir / 'local/dss_configure/docker')
    with locked(work, '.build.lock'):
        help_text = runner.run([dssadmin, 'build-base-image', '--help'], config.command_timeout, 'DSS build capability check')
        required = {'--type', '--mode', '--builder-type', '--tag', r_flag} | option_flags
        if values['source'] == 'build':
            required.add('--distrib')
        validate_capabilities(help_text, required, body)
        server = json_output(runner.run(['docker', 'version', '--format', '{{json .Server}}'],
                                       config.command_timeout, 'Docker server check'), 'Docker server check')
        if 'podman' in json.dumps(server).lower() or server.get('Os') != 'linux':
            raise ConfigureError('A Linux Docker server is required; Podman is not supported.')
        architecture = {'x86_64': 'amd64', 'aarch64': 'arm64'}.get(server.get('Arch'), server.get('Arch'))
        if architecture not in ('amd64', 'arm64'):
            raise ConfigureError('Docker server architecture is unsupported by this build helper.')
        log.record('docker_build_selected', definition=selector, source=values['source'], distribution=values['distribution'],
                   type=body['type'], with_r=body['with_r'], tag=tag, dss_version=version, architecture=architecture)
        archive_result = None
        if values['source'] == 'cdn':
            cache = private_directory(Path(values['download_dir']) if values['download_dir'] else work / 'downloads')
            with locked(cache, '.archive.lock'):
                path, metadata = obtain_archive(cache, version, values['distribution'], values['archive_variant'],
                                                architecture, log, fetch, config.ca_bundle, values['download_timeout'])
                if tag in metadata['tags']:
                    raise ConfigureError('Output image tag conflicts with a CDN base tag; choose a distinct output tag.')
                runner.run(['docker', 'load', '-i', str(path)], values['build_timeout'], 'CDN image load')
                for base_tag in metadata['tags']:
                    image_info(runner, config, base_tag, architecture)
                archive_result = {'path': str(path), 'sha256': metadata['sha256']}
        runner.run(command, values['build_timeout'], 'DSS base image build')
        image_id = image_info(runner, config, tag, architecture)
        result = {'status': 'built', 'definition': selector, 'type': body['type'], 'source': values['source'],
                  'with_r': body['with_r'], 'tag': tag, 'image_id': image_id, 'architecture': architecture, 'dss_version': version}
        if 'with_cuda' in body:
            result['with_cuda'] = body['with_cuda']
        if 'cuda_version' in body:
            result['cuda_version'] = body['cuda_version']
        if 'with_xgboost_gpu_support' in body:
            result['with_xgboost_gpu_support'] = body['with_xgboost_gpu_support']
        if archive_result:
            result['archive'] = archive_result
        log.record('docker_build_complete', **result)
        return result
