"""Docker JSON option mapping and preflight checks, without invoking Docker/DSS."""
from tests import ROOT
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from dss_configure.lib.config import Config, ConfigureError
from dss_configure.lib.docker_host import CommandRunner
from dss_configure.lib.docker_options import build_options, parse_additional, redact_build_command, validate_capabilities, validate_input_files
from dss_configure.tasks.docker import build_base_image, load_image

PYTHON_ARGS = ['--without-py36', '--without-py38', '--without-py39', '--without-py312', '--with-py311', '--with-py310']
CORE_HELP = '--type --distrib --mode --builder-type --tag --with-r --without-r'


class DockerOptionTests(unittest.TestCase):
    def test_original_command_flags_have_a_json_representation(self):
        body = {'with_cuda': False, 'with_xgboost_gpu_support': False, 'additional_args': PYTHON_ARGS}
        args, flags, groups = build_options(body, 'build')
        self.assertEqual(args, ['--without-cuda', '--without-xgboost-gpu-support', *PYTHON_ARGS])
        self.assertTrue(set(PYTHON_ARGS) <= flags)
        self.assertEqual([flag for flag, values in groups], PYTHON_ARGS)

    def test_typed_cuda_version_and_positive_xgboost_use_documented_default(self):
        args, flags, _ = build_options({'with_cuda': True, 'cuda_version': '11.8', 'with_xgboost_gpu_support': True}, 'build')
        self.assertEqual(args, ['--with-cuda', '--cuda-version', '11.8'])
        self.assertNotIn('--with-xgboost-gpu-support', flags)
        validate_capabilities('--with-cuda --cuda-version {11.8}', flags, {'cuda_version': '11.8'})
        with self.assertRaisesRegex(ConfigureError, 'CUDA version'):
            validate_capabilities('--with-cuda --cuda-version {11.8}', flags, {'cuda_version': '12.0'})

    def test_legacy_definitions_do_not_gain_gpu_or_python_flags(self):
        self.assertEqual(build_options({}, 'build'), ([], set(), []))
        self.assertEqual(build_options({}, 'cdn'), ([], set(), []))

    def test_invalid_gpu_combinations_fail(self):
        for body in ({'with_cuda': 'false'}, {'with_xgboost_gpu_support': 'false'}, {'cuda_version': '11.8'},
                     {'with_cuda': False, 'with_xgboost_gpu_support': True}, {'with_cuda': True, 'cuda_version': 11.8}):
            with self.subTest(body=body), self.assertRaises(ConfigureError):
                build_options(body, 'build')

    def test_cdn_does_not_claim_to_customize_published_image(self):
        for body in ({'with_cuda': False}, {'with_xgboost_gpu_support': False}, {'additional_args': PYTHON_ARGS}):
            with self.subTest(body=body), self.assertRaisesRegex(ConfigureError, 'source build'):
                build_options(body, 'cdn')

    def test_duplicate_or_conflicting_python_flags_fail(self):
        for args in (['--with-py311', '--without-py311'], ['--with-py311', '--with-py311'], ['--with-py311=true']):
            with self.subTest(args=args), self.assertRaises(ConfigureError):
                parse_additional(args)

    def test_core_and_dangerous_override_options_are_not_accepted(self):
        for args in (['--mode', 'build-push'], ['--tag=other:tag'], ['--type', 'spark'], ['--builder-type', 'OPENSHIFT'],
                     ['--source-image=other:tag'], ['--help'], ['--with-cuda'], ['--target-registry', 'registry'],
                     ['--docker-build-opt=--push'], ['--docker-build-opt=--output=type=registry']):
            with self.subTest(args=args), self.assertRaises(ConfigureError):
                parse_additional(args)

    def test_additional_values_remain_individual_tokens_with_spaces(self):
        args = ['--system-packages', 'htop,postgresql-devel', '--https-proxy', 'https://user:private-value@proxy:443',
                '--docker-build-opt=--no-cache', '--docker-build-opt=--label=purpose=custom image']
        emitted, flags, groups = build_options({'additional_args': args}, 'build')
        self.assertEqual(emitted, args)
        self.assertIn('--https-proxy', flags)
        self.assertEqual(groups[-1][1], ['--label=purpose=custom image'])
        safe = redact_build_command(['dssadmin', 'build-base-image', *args])
        self.assertNotIn('private-value', repr(safe))
        self.assertNotIn('purpose=custom image', repr(safe))
        self.assertIn('--docker-build-opt=[REDACTED]', safe)

    def test_copy_option_requires_two_values_and_safe_relative_destination(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root).resolve() / 'custom file.txt'
            path.write_text('data')
            groups = parse_additional(['--copy-to-buildenv', str(path), 'custom file.txt'])
            validate_input_files(groups)
            for args in (['--copy-to-buildenv', str(path)], ['--copy-to-buildenv', str(path), '../escape'],
                         ['--dockerfile-append', 'relative.txt']):
                with self.subTest(args=args), self.assertRaises(ConfigureError):
                    parse_additional(args)
            path.unlink()
            with self.assertRaises(ConfigureError):
                validate_input_files(groups)

    def test_help_matching_is_exact_for_python_flag_names(self):
        with self.assertRaisesRegex(ConfigureError, 'requested flags'):
            validate_capabilities('--with-py310', {'--with-py31'}, {})
        validate_capabilities('--with-py310 --without-py312', {'--with-py310', '--without-py312'}, {})

    def test_malformed_argument_lists_fail(self):
        for args in ('--with-py311', [True], [None], ['--http-proxy'], ['--http-proxy', 'line\nbreak']):
            with self.subTest(args=args), self.assertRaises(ConfigureError):
                parse_additional(args)

    def test_real_command_boundary_logs_redacted_options(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root).resolve()
            script = root / 'read_args.py'
            script.write_text('import sys\nassert sys.argv[1:] == ["--https-proxy", "https://user:private-value@proxy"]\n')
            log = MagicMock()
            runner = CommandRunner(Config(root), log)
            runner.run([sys.executable, str(script), '--https-proxy', 'https://user:private-value@proxy'], 10, 'offline test')
            self.assertNotIn('private-value', repr(log.mock_calls))
            self.assertIn('[REDACTED]', repr(log.mock_calls))


class DockerOptionsIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.data = self.root / 'data'
        self.data.mkdir()
        (self.data / 'install.ini').write_text('[general]\ninstallid=TEST_ID\n')
        self.definitions = self.root / 'definitions/docker'
        self.definitions.mkdir(parents=True)
        self.body = {'type': 'container-exec', 'with_r': False, 'tag': 'exec:slim', 'with_cuda': False,
                     'with_xgboost_gpu_support': False, 'additional_args': PYTHON_ARGS}
        self.help = CORE_HELP + ' --without-cuda --without-xgboost-gpu-support ' + ' '.join(PYTHON_ARGS)
        self.calls = []
        self.runner = MagicMock()
        self.runner.run.side_effect = self.command
        guard = patch('dss_configure.tasks.docker.validate_account')
        guard.start()
        self.addCleanup(guard.stop)

    def command(self, args, timeout, stage):
        self.calls.append((args, stage))
        if args[-1] == '--help':
            return self.help
        if args[:2] == ['docker', 'version']:
            return json.dumps({'Os': 'linux', 'Arch': 'amd64'})
        if args[:3] == ['docker', 'image', 'ls']:
            return ''
        return json.dumps({'Id': 'sha256:' + 'a' * 64, 'Os': 'linux', 'Architecture': 'amd64', 'RepoTags': ['exec:slim']})

    def build(self):
        (self.definitions / 'slim.json').write_text(json.dumps(self.body))
        body = load_image('slim', self.definitions)
        return build_base_image(Config(self.data, docker={}), 'slim', body, self.definitions,
                                {'version': '15.3.0'}, MagicMock(), self.runner)

    def test_extended_json_reaches_dssadmin_without_shell_reparsing(self):
        result = self.build()
        args = next(args for args, stage in self.calls if stage == 'DSS base image build')
        self.assertEqual(args[-8:], ['--without-cuda', '--without-xgboost-gpu-support', *PYTHON_ARGS])
        self.assertFalse(result['with_cuda'])
        self.assertFalse(result['with_xgboost_gpu_support'])
        self.assertEqual(result['tag'], 'exec:slim')

    def test_missing_python_flag_fails_before_docker_or_build(self):
        self.help = CORE_HELP + ' --without-cuda --without-xgboost-gpu-support --with-py310'
        with self.assertRaisesRegex(ConfigureError, 'requested flags'):
            self.build()
        self.assertEqual(len(self.calls), 1)

    def test_cdn_command_omits_build_only_distrib_argument(self):
        # Verify the source-specific command construction without downloading.
        self.body = {'type': 'container-exec', 'with_r': True, 'source': 'cdn', 'tag': 'exec:slim'}
        self.help = CORE_HELP.replace('--distrib ', '')
        with patch('dss_configure.tasks.docker.obtain_archive', return_value=(self.root / 'archive.tar.gz', {'tags': [], 'sha256': 'fake-digest'})):
            self.build()
        args = next(args for args, stage in self.calls if stage == 'DSS base image build')
        self.assertNotIn('--distrib', args)
        self.assertIn('use', args)


class BuiltinPythonRegressionTests(unittest.TestCase):
    def test_slim_example_keeps_required_builtin_python(self):
        import json
        from pathlib import Path
        body = json.loads((Path(__file__).resolve().parents[1] / 'examples/docker/example-exec-slim.json').read_text())
        self.assertIn('--with-py312', body['additional_args'])
        self.assertNotIn('--without-py312', body['additional_args'])

    def test_missing_builtin_python_diagnostic_suppresses_raw_output(self):
        from dss_configure.lib.docker_host import command_reason
        output = 'build/_create-virtualenv.sh: line 13: python3.12: command not found\npassword=private-value https://private-host/'
        reason = command_reason(output)
        self.assertIn('--with-py312', reason)
        self.assertNotIn('private-value', reason)
        self.assertNotIn('private-host', reason)
