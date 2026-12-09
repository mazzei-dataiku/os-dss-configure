"""Download and inspect official Dataiku Docker-save archives without extraction."""
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import ssl
import tarfile
import tempfile
from urllib import request, error
from urllib.parse import urlsplit

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.docker_config import expand_tag

CDN_ROOT = 'https://cdn.downloads.dataiku.com/public/dss'


class HTTPSRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != 'https':
            raise ConfigureError('Refusing a non-HTTPS archive redirect.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, destination, timeout, ca_bundle=None):
    context = ssl.create_default_context(cafile=str(ca_bundle) if ca_bundle else None)
    opener = request.build_opener(HTTPSRedirect(), request.HTTPSHandler(context=context))
    try:
        with opener.open(url, timeout=timeout) as response, open(destination, 'wb') as target:
            expected = response.headers.get('Content-Length')
            expected = int(expected) if expected and expected.isdigit() else None
            if expected is not None and expected > shutil.disk_usage(Path(destination).parent).free:
                raise ConfigureError('Insufficient download-cache space for the CDN archive.')
            count = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                target.write(chunk)
                count += len(chunk)
            target.flush()
            os.fsync(target.fileno())
            if not count or (expected is not None and count != expected):
                raise ConfigureError('CDN archive download was empty or incomplete; no archive loaded.')
    except error.HTTPError as exc:
        raise ConfigureError('CDN archive download failed (HTTP ' + str(exc.code) + '). Check the installed DSS version, distribution, and published archive variant; no older-version fallback was attempted.') from None
    except (error.URLError, OSError) as exc:
        raise ConfigureError('CDN archive download failed (' + type(exc).__name__ + '). Check network access and TLS trust; raw URL/error contents were suppressed.') from None


def _json_member(archive, member):
    if not member.isfile() or member.size > 1024 * 1024:
        raise ConfigureError('Invalid or oversized Docker archive metadata.')
    stream = archive.extractfile(member)
    if stream is None:
        raise ConfigureError('Cannot read Docker archive metadata.')
    return json.loads(stream.read())


def inspect_archive(path, version, architecture):
    """Validate Docker manifest and architecture; never extract paths/layers."""
    try:
        manifest = None
        with tarfile.open(path, mode='r|gz') as archive:
            for member in archive:
                if member.name in ('manifest.json', './manifest.json'):
                    manifest = _json_member(archive, member)
                    break
        if not isinstance(manifest, list) or not manifest or len(manifest) > 32:
            raise ConfigureError('Archive must contain a Docker-save manifest with tagged images.')
        tags = []
        configs = set()
        for item in manifest:
            if not isinstance(item, dict) or not isinstance(item.get('RepoTags'), list) or not item['RepoTags']:
                raise ConfigureError('Archive contains an untagged or invalid image manifest.')
            config = item.get('Config')
            if not isinstance(config, str) or config.startswith('/') or '..' in Path(config).parts:
                raise ConfigureError('Archive contains an invalid image configuration path.')
            configs.add(config)
            for tag in item['RepoTags']:
                if not isinstance(tag, str) or '$' in tag or not re.search(r'(?<![A-Za-z0-9.])' + re.escape(version) + r'(?![A-Za-z0-9.])', tag):
                    raise ConfigureError('Archive image tags do not match the installed DSS version.')
                expand_tag(tag, version, '')  # Validate a literal Docker reference.
                tags.append(tag)
        found = set()
        with tarfile.open(path, mode='r|gz') as archive:
            for member in archive:
                if member.name in configs:
                    config = _json_member(archive, member)
                    if not isinstance(config, dict) or config.get('os') != 'linux' or config.get('architecture') != architecture:
                        raise ConfigureError('CDN image OS/architecture does not match the Docker server; no archive loaded.')
                    found.add(member.name)
        if found != configs:
            raise ConfigureError('Archive image configuration metadata is missing.')
        digest = hashlib.sha256()
        with open(path, 'rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
        return {'tags': list(dict.fromkeys(tags)), 'sha256': digest.hexdigest()}
    except (tarfile.TarError, OSError, ValueError, EOFError):
        raise ConfigureError('CDN archive is corrupt or has invalid metadata. No archive loaded; inspect the cache before retrying.') from None


def obtain_archive(cache, version, distribution, variant, architecture, log, fetch=download, ca_bundle=None, timeout=120):
    name = 'dataiku-dss-ALL-base_dss-' + version + '-' + distribution + '-' + variant + '.tar.gz'
    target = cache / name
    if target.is_symlink():
        raise ConfigureError('Refusing a symlinked archive cache file.')
    if target.exists():
        metadata = inspect_archive(target, version, architecture)
        log.record('docker_archive_cached', archive=str(target), **metadata)
        return target, metadata
    url = CDN_ROOT + '/' + version + '/container-images/' + name
    fd, partial_name = tempfile.mkstemp(prefix=name + '.', suffix='.partial', dir=cache)
    os.close(fd)
    partial = Path(partial_name)
    try:
        log.record('docker_archive_download', url=url, archive=str(target))
        fetch(url, partial, timeout, ca_bundle)
        metadata = inspect_archive(partial, version, architecture)
        os.replace(str(partial), str(target))
        log.record('docker_archive_ready', archive=str(target), **metadata)
        return target, metadata
    finally:
        if partial.exists():
            partial.unlink()
