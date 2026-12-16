"""Offline Docker build/archive tests. No Docker, DSS, or external downloads."""
from tests import ROOT
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from dss_configure import cli as dss_configure
from dss_configure.lib.config import Config, ConfigureError, config_from_dict
from dss_configure.lib.docker_config import docker_settings, expand_tag
from dss_configure.lib.docker_archive import inspect_archive, obtain_archive
from dss_configure.lib.docker_host import command_reason
from dss_configure.tasks.docker import build_base_image, load_image, validate_account, private_directory, locked

VERSION = '15.3.0'
BASE_TAG = 'dataiku-base:15.3.0-almalinux9-r4-py3.12'
IMAGE_ID = 'sha256:' + 'a' * 64


def make_archive(path, tag=BASE_TAG, architecture='amd64', os_name='linux'):
    with tarfile.open(path, 'w:gz') as archive:
        data = {'manifest.json': [{'Config': 'config.json', 'RepoTags': [tag], 'Layers': []}],
                'config.json': {'architecture': architecture, 'os': os_name}}
        for name, value in data.items():
            payload = json.dumps(value).encode()
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))


class Runner:
    def __init__(self):
        self.calls = []
        self.help = '--type --distrib --mode --builder-type --tag --with-r --without-r'
        self.platform_name = 'Docker Engine'
        self.architecture = 'amd64'
        self.image_architecture = 'amd64'
        self.fail_build = False
        self.bad_image_id = False
        self.local_tags = []
        self.fail_removal = False
    def run(self, args, timeout, stage):
        self.calls.append((args, timeout, stage))
        if args[-1] == '--help':
            return self.help
        if args[:2] == ['docker', 'version']:
            return json.dumps({'Platform': {'Name': self.platform_name}, 'Os': 'linux', 'Arch': self.architecture})
        if args[:3] == ['docker', 'image', 'ls']:
            return '\n'.join(json.dumps({'Repository': repo, 'Tag': tag})
                             for repo, tag in (ref.rsplit(':', 1) for ref in self.local_tags))
        if args[:3] == ['docker', 'image', 'rm']:
            if self.fail_removal:
                raise ConfigureError('simulated removal failure')
            self.local_tags.remove(args[-1])
        if args[:3] == ['docker', 'image', 'inspect']:
            return json.dumps({'Id': 'invalid' if self.bad_image_id else IMAGE_ID, 'Os': 'linux',
                               'Architecture': self.image_architecture, 'RepoTags': [args[-1]]})
        if args[1:2] == ['build-base-image'] and self.fail_build:
            raise ConfigureError('simulated build failure')
        return ''


class DockerBuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.data = self.root / 'data'
        self.data.mkdir()
        (self.data / 'install.ini').write_text('[general]\ninstallid = TEST_ID\n')
        self.definitions = self.root / 'definitions/docker'
        self.definitions.mkdir(parents=True)
        self.body = {'type': 'container-exec', 'with_r': False,
                     'tag': 'customer-exec-python:dss-${dss_version}-${install_id}'}
        self.config = Config(self.data, docker={})
        self.runtime = {'version': VERSION}
        self.runner = Runner()
        self.log = MagicMock()
        self.fetch_calls = []
        patcher = patch('dss_configure.tasks.docker.validate_account')
        patcher.start()
        self.addCleanup(patcher.stop)

    def fetch(self, url, destination, timeout, ca_bundle):
        self.fetch_calls.append((url, timeout, ca_bundle))
        make_archive(destination)

    def build(self, body=None, config=None):
        body = body or self.body
        (self.definitions / 'exec.json').write_text(json.dumps(body))
        return build_base_image(config or self.config, 'exec', body, self.definitions,
                                self.runtime, self.log, self.runner, self.fetch)

    def test_stock_registry_build_uses_mode_build_and_no_download_or_load(self):
        result = self.build()
        args, timeout, stage = next(call for call in self.runner.calls if call[2] == 'DSS base image build')
        self.assertEqual(args, [str(self.data / 'bin/dssadmin'), 'build-base-image', '--type', 'container-exec',
                                '--distrib', 'almalinux9', '--mode', 'build', '--builder-type', 'DOCKER',
                                '--tag', 'customer-exec-python:dss-15.3.0-TEST_ID', '--without-r'])
        self.assertEqual(timeout, 7200)
        self.assertEqual(result['image_id'], IMAGE_ID)
        self.assertFalse(self.fetch_calls)
        self.assertFalse(any(args[:2] == ['docker', 'load'] for args, _, _ in self.runner.calls))
        self.assertFalse(any(any(word in args for word in ('prune', 'rm', 'rmi', 'push')) for args, _, _ in self.runner.calls))

    def test_rebuild_removes_exact_tag_and_matching_ecr_alias_only(self):
        target = 'customer-exec-python:dss-15.3.0-TEST_ID'
        registry = '000000000000.dkr.ecr.us-west-2.amazonaws.com/'
        alias = registry + target
        protected = '111111111111.dkr.ecr.us-east-1.amazonaws.com/' + target
        (self.definitions / 'published.json').write_text(json.dumps({**self.body, 'tag': protected}))
        unrelated = [
            registry + 'other/' + target,
            registry + 'customer-exec-python-slim:dss-15.3.0-TEST_ID',
            registry + 'customer-exec-python:dss-15.3.0-beta3-TEST_ID',
            'other-registry.example.com/' + target,
            protected,
        ]
        self.runner.local_tags = [target, alias, *unrelated]
        result = self.build()
        self.assertEqual(result['removed_local_tags'], [alias, target])
        self.assertEqual(self.runner.local_tags, unrelated)
        stages = [stage for _, _, stage in self.runner.calls]
        self.assertLess(max(i for i, stage in enumerate(stages) if stage == 'Docker output tag removal'),
                        stages.index('DSS base image build'))
        commands = [args for args, _, stage in self.runner.calls if stage == 'Docker output tag removal']
        self.assertEqual(commands, [['docker', 'image', 'rm', '--no-prune', '--', ref] for ref in [alias, target]])

    def test_removal_failure_aborts_build(self):
        self.runner.local_tags = ['customer-exec-python:dss-15.3.0-TEST_ID']
        self.runner.fail_removal = True
        with self.assertRaisesRegex(ConfigureError, 'simulated removal failure'):
            self.build()
        self.assertFalse(any(stage == 'DSS base image build' for _, _, stage in self.runner.calls))

    def test_r_variant_has_its_own_tag_and_flag(self):
        result = self.build({**self.body, 'with_r': True, 'tag': 'customer-exec-r:dss-${dss_version}-${install_id}'})
        args = next(args for args, _, stage in self.runner.calls if stage == 'DSS base image build')
        self.assertIn('--with-r', args)
        self.assertNotIn('--without-r', args)
        self.assertEqual(result['tag'], 'customer-exec-r:dss-15.3.0-TEST_ID')

    def test_cdn_download_load_use_and_cache_reuse(self):
        body = {**self.body, 'source': 'cdn', 'with_r': True}
        result = self.build(body)
        self.assertEqual(result['source'], 'cdn')
        self.assertIn('/15.3.0/container-images/dataiku-dss-ALL-base_dss-15.3.0-almalinux9-r4-py3.12.tar.gz', self.fetch_calls[0][0])
        stages = [stage for _, _, stage in self.runner.calls]
        self.assertLess(stages.index('CDN image load'), stages.index('DSS base image build'))
        args = next(args for args, _, stage in self.runner.calls if stage == 'DSS base image build')
        self.assertEqual(args[args.index('--mode') + 1], 'use')
        self.assertEqual(len(result['archive']['sha256']), 64)
        self.assertTrue(Path(result['archive']['path']).exists())
        self.build(body)
        self.assertEqual(len(self.fetch_calls), 1)

    def test_no_r_cdn_request_refused_before_commands_or_download(self):
        with self.assertRaisesRegex(ConfigureError, 'contain R'):
            self.build({**self.body, 'source': 'cdn'})
        self.assertFalse(self.runner.calls)
        self.assertFalse(self.fetch_calls)

    def test_definition_overrides_common_source_for_no_r(self):
        config = Config(self.data, docker={'source': 'cdn'})
        self.assertEqual(self.build({**self.body, 'source': 'build'}, config)['source'], 'build')
        self.assertFalse(self.fetch_calls)

    def test_duplicate_output_tags_fail_before_build(self):
        (self.definitions / 'other.json').write_text(json.dumps({**self.body, 'with_r': True}))
        with self.assertRaisesRegex(ConfigureError, 'distinct tag'):
            self.build()
        self.assertFalse(self.runner.calls)

    def test_unsupported_installed_dss_flag_fails_before_loading_archive(self):
        self.runner.help = '--type --distrib --mode --builder-type --tag'
        with self.assertRaisesRegex(ConfigureError, 'requested flags'):
            self.build({**self.body, 'source': 'cdn', 'with_r': True})
        self.assertFalse(self.fetch_calls)
        self.assertEqual(len(self.runner.calls), 1)

    def test_architecture_mismatch_in_archive_prevents_load_and_build(self):
        self.runner.architecture = 'arm64'
        with self.assertRaisesRegex(ConfigureError, 'architecture'):
            self.build({**self.body, 'source': 'cdn', 'with_r': True})
        self.assertFalse(any(stage in ('CDN image load', 'DSS base image build') for _, _, stage in self.runner.calls))
        cache = self.data / 'local/dss_configure/docker/downloads'
        self.assertFalse(list(cache.glob('*.partial')))
        self.assertFalse(list(cache.glob('*.tar.gz')))

    def test_build_failure_does_not_report_success_or_cleanup(self):
        self.runner.fail_build = True
        with self.assertRaisesRegex(ConfigureError, 'simulated build failure'):
            self.build()
        self.assertFalse(any(stage == 'image verification' for _, _, stage in self.runner.calls))

    def test_podman_is_refused_before_build_or_archive_download(self):
        self.runner.platform_name = 'Podman Engine'
        with self.assertRaisesRegex(ConfigureError, 'Podman'):
            self.build()
        self.assertFalse(any(stage == 'DSS base image build' for _, _, stage in self.runner.calls))
        self.assertFalse(self.fetch_calls)

    def test_active_build_lock_prevents_second_build(self):
        work = private_directory(self.data / 'local/dss_configure/docker')
        with locked(work, '.build.lock'):
            with self.assertRaisesRegex(ConfigureError, 'Another Docker build'):
                self.build()
        self.assertFalse(self.runner.calls)

    def test_output_image_must_have_valid_id_and_matching_architecture(self):
        self.runner.bad_image_id = True
        with self.assertRaisesRegex(ConfigureError, 'image ID'):
            self.build()
        self.runner.bad_image_id = False
        self.runner.image_architecture = 'arm64'
        with self.assertRaisesRegex(ConfigureError, 'architecture'):
            self.build()

    def test_config_validation_and_legacy_configs(self):
        self.assertIsNone(config_from_dict({'data_dir': '/data/dss'}).docker)
        self.assertEqual(docker_settings(Config(self.data, docker={}))['source'], 'build')
        for docker in ({'source': 'use'}, {'builder': 'PODMAN'}, {'build_timeout': 0}, {'download_dir': '/'}, {'distribution': '../../escape'}, {'archive_variant': '../bad'}, {'cleanup': True}):
            with self.subTest(docker=docker), self.assertRaises(ConfigureError):
                config_from_dict({'data_dir': '/data/dss', 'docker': docker})

    def test_definition_validation_excludes_shell_and_cleanup_options(self):
        for changes in ({'type': 'anything'}, {'with_r': 'false'}, {'args': ['system', 'prune']}, {'tag': ''}):
            with self.subTest(changes=changes):
                (self.definitions / 'exec.json').write_text(json.dumps({**self.body, **changes}))
                with self.assertRaises(ConfigureError):
                    load_image('exec', self.definitions)
        for tag in ('repo:$(secret)', 'https://user:password@host/image:tag', 'repo:${unknown}', '--bad:tag'):
            with self.subTest(tag=tag), self.assertRaises(ConfigureError):
                expand_tag(tag, VERSION, 'TEST_ID')

    def test_cli_build_bypasses_admin_key_and_api_client(self):
        args = dss_configure.build_parser().parse_args(['--build-base-image', 'exec'])
        with patch('dss_configure.cli.load_config', return_value=self.config), patch('dss_configure.cli.load_image', return_value=self.body), patch('dss_configure.cli.bootstrap', return_value=self.runtime), patch('dss_configure.cli.build_base_image', return_value={'status': 'built'}) as build, patch('dss_configure.cli.temporary_admin_key') as key, patch('dss_configure.cli.api_client') as client, redirect_stdout(io.StringIO()):
            self.assertEqual(dss_configure.run(args, self.log), 0)
        build.assert_called_once()
        key.assert_not_called()
        client.assert_not_called()

    def test_password_options_are_refused_for_builds(self):
        with patch('dss_configure.cli.RunLog') as log, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            dss_configure.main(['--build-base-image', 'exec', '--pass'])
        log.assert_not_called()


class DockerExampleTagTests(unittest.TestCase):
    def test_examples_use_lowercase_install_id_and_distinct_versioned_tags(self):
        root = ROOT / 'examples/docker'
        actual_id = 'CYAVUhql2LE4mKJ1SZrIqXLH'
        expanded = {}
        for path in root.glob('*.json'):
            body = json.loads(path.read_text())
            tag = expand_tag(body['tag'], '15.3.0', actual_id)
            self.assertTrue(tag.startswith('dku-'))
            self.assertIn(actual_id.lower(), tag)
            self.assertTrue(tag.endswith(':dss-15.3.0'))
            expanded[path.name] = tag
        self.assertEqual(len(set(expanded.values())), len(expanded))
        self.assertEqual(expanded['example-exec-r.json'], 'dku-exec-base-cyavuhql2le4mkj1szriqxlh:dss-15.3.0')
        self.assertEqual(expanded['example-spark.json'], 'dku-spark-base-cyavuhql2le4mkj1szriqxlh:dss-15.3.0')
        self.assertIn('-without-r:', expanded['example-exec-python.json'])

    def test_original_install_id_placeholder_keeps_its_casing(self):
        self.assertEqual(expand_tag('custom:dss-${dss_version}-${install_id}', '15.3.0', 'MixedCaseID'), 'custom:dss-15.3.0-MixedCaseID')


class ArchiveTests(unittest.TestCase):
    def test_corrupt_archive_rejected_without_extracting(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'archive.tar.gz'
            path.write_bytes(b'not gzip')
            with self.assertRaises(ConfigureError):
                inspect_archive(path, VERSION, 'amd64')
            self.assertEqual(list(Path(root).iterdir()), [path])

    def test_wrong_dss_version_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'archive.tar.gz'
            make_archive(path, tag='dataiku-base:15.3.01-almalinux9-r4-py3.12')
            with self.assertRaisesRegex(ConfigureError, 'DSS version'):
                inspect_archive(path, VERSION, 'amd64')

    def test_failed_download_preserves_existing_files_and_removes_only_own_partial(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root)
            sentinel = cache / 'keep-this-image.tar.gz'
            sentinel.write_bytes(b'keep')
            def failed(url, target, timeout, ca_bundle):
                target.write_bytes(b'incomplete')
                raise ConfigureError('download failure')
            with self.assertRaises(ConfigureError):
                obtain_archive(cache, VERSION, 'almalinux9', 'r4-py3.12', 'amd64', MagicMock(), failed)
            self.assertEqual(list(cache.iterdir()), [sentinel])
            self.assertEqual(sentinel.read_bytes(), b'keep')

    def test_diagnostic_does_not_echo_raw_build_secrets(self):
        reason = command_reason('permission denied https://user:private-value@registry token=secret')
        self.assertNotIn('private-value', reason)
        self.assertNotIn('token=secret', reason)

    def test_root_cannot_run_builds(self):
        with patch('dss_configure.tasks.docker.sys.platform', 'linux'), patch('dss_configure.tasks.docker.os.getuid', return_value=0):
            with self.assertRaisesRegex(ConfigureError, 'non-root'):
                validate_account(Config(Path('/unused')))


class CommandBoundaryTests(unittest.TestCase):
    def test_failed_command_output_is_not_persisted(self):
        import sys
        from dss_configure.lib.docker_host import CommandRunner
        with tempfile.TemporaryDirectory() as root:
            root = Path(root).resolve()
            script = root / 'fake_build.py'
            script.write_text("import sys\nprint('credential-sensitive-value')\nsys.exit(7)\n")
            log = MagicMock()
            runner = CommandRunner(Config(root), log)
            with self.assertRaisesRegex(ConfigureError, 'exit 7') as error:
                runner.run([sys.executable, str(script)], 10, 'offline fake build')
            self.assertNotIn('credential-sensitive-value', str(error.exception) + repr(log.mock_calls))

    def test_timeout_stops_only_the_started_client_and_reports_uncertainty(self):
        import sys
        import time
        from dss_configure.lib.docker_host import CommandRunner
        with tempfile.TemporaryDirectory() as root:
            root = Path(root).resolve()
            script = root / 'fake_build.py'
            script.write_text('import time\ntime.sleep(30)\n')
            runner = CommandRunner(Config(root), MagicMock())
            started = time.monotonic()
            with self.assertRaisesRegex(ConfigureError, 'Docker daemon work may still continue'):
                runner.run([sys.executable, str(script)], 1, 'offline fake build')
            self.assertLess(time.monotonic() - started, 10)

    def test_https_redirect_cannot_downgrade(self):
        from dss_configure.lib.docker_archive import HTTPSRedirect
        with self.assertRaisesRegex(ConfigureError, 'non-HTTPS'):
            HTTPSRedirect().redirect_request(None, None, 302, '', {}, 'http://untrusted/archive')
