"""Offline tests only: fake dsscli and SDK, no DSS or credentials required."""
from tests import ROOT
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from dss_configure import cli as dss_configure
from dss_configure.lib.auth import parse_key, temporary_admin_key
from dss_configure.lib.config import Config, ConfigureError, load_config
from dss_configure.lib.runlog import redact
from dss_configure.lib.passwords import prompt_encrypt_save, environment_password
from dss_configure.tasks.connections import add_connection, load_connection


class HelpTests(unittest.TestCase):
    def test_no_arguments_shows_help_without_logging_or_api(self):
        with patch('dss_configure.cli.RunLog') as log, patch('dss_configure.cli.bootstrap') as runtime:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(dss_configure.main([]), 0)
            self.assertIn('usage:', output.getvalue())
            log.assert_not_called()
            runtime.assert_not_called()

    def test_help_does_not_create_logs(self):
        for flag in ['-h', '--help']:
            with self.subTest(flag=flag), patch('dss_configure.cli.RunLog') as log:
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as error:
                    dss_configure.main([flag])
                self.assertEqual(error.exception.code, 0)
                log.assert_not_called()

    def test_help_uses_concise_usage_and_named_sections(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as error:
            dss_configure.main(['--help'])
        text = output.getvalue()
        self.assertEqual(error.exception.code, 0)
        self.assertIn('usage: dss_configure.py ACTION [credential helper]', text)
        self.assertIn('Setup & Test:', text)
        self.assertIn('OS Actions:', text)
        self.assertIn('DSS Actions:', text)
        self.assertIn('Credential helpers:', text)
        self.assertIn('Choose one action.', text)
        self.assertNotIn('(--setup | --setup-mus-os', text)

    def test_invalid_arguments_do_not_create_logs(self):
        with patch('dss_configure.cli.RunLog') as log:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                dss_configure.main(['--unknown'])
            self.assertEqual(error.exception.code, 2)
            log.assert_not_called()


class RemovedOptionsTests(unittest.TestCase):
    def test_removed_options_fail_before_logging(self):
        for argv in [['--config', '/tmp/other.json', '--test'], ['--clone-connection', 'source', 'target']]:
            with self.subTest(argv=argv), patch('dss_configure.cli.RunLog') as log:
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    dss_configure.main(argv)
                self.assertEqual(error.exception.code, 2)
                log.assert_not_called()


class AuthenticationTests(unittest.TestCase):
    def test_log_prefix_and_array(self):
        key = parse_key('[INFO] creating key\n[{"id":"test-id","key":"fake-value"}]\n')
        self.assertEqual(key['id'], 'test-id')

    def test_invalid_output_is_not_exposed(self):
        with self.assertRaises(ConfigureError) as error:
            parse_key('credential-must-never-appear')
        self.assertNotIn('credential-must-never-appear', str(error.exception))

    def test_cleanup_after_task_failure(self):
        with patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"test-id","key":"fake-value"}]', '']) as run:
            with self.assertRaisesRegex(RuntimeError, 'task failed'):
                with temporary_admin_key(Config(Path('/unused'))) as key:
                    self.assertEqual(key, 'fake-value')
                    raise RuntimeError('task failed')
        self.assertEqual(run.call_args.args[1], ['api-key-delete', 'test-id'])

    def test_cleanup_when_key_value_missing(self):
        with patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"test-id"}]', '']) as run:
            with self.assertRaises(ConfigureError):
                with temporary_admin_key(Config(Path('/unused'))):
                    self.fail('must not execute')
        self.assertEqual(run.call_count, 2)

    def test_cleanup_failure_is_failure(self):
        with patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"test-id","key":"fake-value"}]', ConfigureError('failed')]):
            with self.assertRaisesRegex(ConfigureError, 'cleanup failed'):
                with temporary_admin_key(Config(Path('/unused'))):
                    pass


class RunLogTests(unittest.TestCase):
    def test_nested_credentials_and_keys_are_redacted(self):
        value = {'result': {'api_key': 'hidden', 'password': 'hidden', 'name': 'safe',
                            'nested': [{'authorization': 'hidden', 'url': 'dkuaps-example'}]}}
        result = redact(value)
        self.assertEqual(result['result']['name'], 'safe')
        self.assertNotIn('hidden', json.dumps(result))
        self.assertNotIn('dkuaps-example', json.dumps(result))
        self.assertEqual(value['result']['password'], 'hidden')


class ConfigTests(unittest.TestCase):
    def test_invalid_port_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'config.json'
            path.write_text(json.dumps({'data_dir': '/data/dss', 'port': 99999}))
            with self.assertRaises(ConfigureError):
                load_config(path)

    def test_explicit_install_and_library_paths(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'config.json'
            path.write_text(json.dumps({'data_dir': '/data/dss', 'install_dir': '/opt/custom', 'python_paths': ['/other/python']}))
            config = load_config(path)
            self.assertEqual(config.install_dir, Path('/opt/custom'))
            self.assertEqual(config.python_paths, ('/other/python',))


class EnvironmentPasswordTests(unittest.TestCase):
    def test_exported_value_received_without_prompt(self):
        with patch.dict(os.environ, DEMO_PASSWORD='env-secret'):
            self.assertEqual(environment_password('DEMO_PASSWORD'), 'env-secret')

    def test_missing_empty_and_invalid_variable_names(self):
        for name, environment in [('MISSING_DEMO_PASSWORD', {}), ('EMPTY_DEMO_PASSWORD', {'EMPTY_DEMO_PASSWORD': ''}), ('$PASSWORD', {})]:
            with self.subTest(name=name), patch.dict(os.environ, environment, clear=True):
                with self.assertRaises(ConfigureError):
                    environment_password(name)

    def test_password_options_are_exclusive_and_require_connection(self):
        cases = [['--test', '--get-pass', 'DEMO_PASSWORD'],
                 ['--add-connection', 'demo', '--pass', '--get-pass', 'DEMO_PASSWORD'],
                 ['--add-connection', 'demo', '--get-pass']]
        for argv in cases:
            with self.subTest(argv=argv), patch('dss_configure.cli.RunLog') as log:
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    dss_configure.main(argv)
                log.assert_not_called()


class PasswordTests(unittest.TestCase):
    def test_prompt_encrypts_and_atomically_saves_only_ciphertext(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'entry.json'
            body = {'name': 'demo', 'type': 'Snowflake', 'params': {}, 'creationTag': {'id': 'preserved'}}
            path.write_text(json.dumps(body))
            with patch('dss_configure.lib.passwords.getpass.getpass', return_value='prompt-secret'), patch('dss_configure.lib.passwords.subprocess.run') as run:
                run.return_value = subprocess.CompletedProcess([], 0, '[INFO] loaded\ne:AES:fake-encrypted\n', 'prompt-secret')
                prompt_encrypt_save(Config(Path('/data/dss')), path, body)
            saved = path.read_text()
            self.assertNotIn('prompt-secret', saved)
            self.assertEqual(json.loads(saved)['params']['password'], 'e:AES:fake-encrypted')
            self.assertEqual(json.loads(saved)['creationTag']['id'], 'preserved')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(run.call_args.args[0], ['/data/dss/bin/dku', 'encrypt-password', 'prompt-secret'])

    def test_encrypt_failure_or_invalid_output_does_not_write(self):
        for status, stdout in [(1, 'prompt-secret'), (0, 'not encrypted')]:
            with self.subTest(status=status), tempfile.TemporaryDirectory() as root:
                path = Path(root) / 'entry.json'
                body = {'name': 'demo', 'params': {'password': 'old'}}
                path.write_text(json.dumps(body))
                before = path.read_bytes()
                with patch('dss_configure.lib.passwords.getpass.getpass', return_value='prompt-secret'), patch('dss_configure.lib.passwords.subprocess.run') as run:
                    run.return_value = subprocess.CompletedProcess([], status, stdout, 'prompt-secret')
                    with self.assertRaises(ConfigureError) as error:
                        prompt_encrypt_save(Config(Path('/data/dss')), path, body)
                self.assertNotIn('prompt-secret', str(error.exception))
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(body['params']['password'], 'old')

    def test_empty_password_leaves_file_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'entry.json'
            body = {'name': 'demo', 'params': {}}
            path.write_text(json.dumps(body))
            before = path.read_bytes()
            with patch('dss_configure.lib.passwords.getpass.getpass', return_value=''), patch('dss_configure.lib.passwords.subprocess.run') as run:
                with self.assertRaises(ConfigureError):
                    prompt_encrypt_save(Config(Path('/data/dss')), path, body)
            run.assert_not_called()
            self.assertEqual(path.read_bytes(), before)

    def test_pass_requires_add_connection_before_logging(self):
        with patch('dss_configure.cli.RunLog') as log, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                dss_configure.main(['--test', '--pass'])
            log.assert_not_called()


class ConnectionTests(unittest.TestCase):
    def test_no_pass_keeps_password_values_as_supplied(self):
        for params in [{}, {'password': ''}, {'password': 'plaintext'}, {'password': 'e:AES:local-value'}]:
            with self.subTest(params=params), tempfile.TemporaryDirectory() as root:
                path = Path(root) / 'entry.json'
                body = {'name': 'demo', 'type': 'Snowflake', 'params': params}
                path.write_text(json.dumps(body))
                before = path.read_bytes()
                self.assertEqual(load_connection('entry', root)['params'], params)
                self.assertEqual(path.read_bytes(), before)

    def test_traversal_rejected(self):
        with self.assertRaises(ConfigureError):
            load_connection('../outside', '/tmp')

    def test_exported_metadata_ignored_but_unsupported_fields_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'entry.json'
            body = {'name': 'demo', 'type': 'Snowflake', 'params': {}, 'creationTag': {'id': 'old'}}
            path.write_text(json.dumps(body))
            self.assertNotIn('creationTag', load_connection('entry', root))
            body['allowWrite'] = False
            path.write_text(json.dumps(body))
            with self.assertRaisesRegex(ConfigureError, 'unsupported'):
                load_connection('entry', root)

    def test_existing_never_created_modified_or_deleted(self):
        client = MagicMock()
        client.list_connections.return_value = {'demo': {}}
        prepare = MagicMock()
        body = {'name': 'demo', 'type': 'Snowflake', 'params': {}}
        self.assertEqual(add_connection(client, body, prepare=prepare),
                         {'status': 'already_exists', 'connection': 'demo'})
        client.create_connection.assert_not_called()
        client.get_connection.assert_not_called()
        prepare.assert_not_called()

    def test_permission_error_is_not_absence(self):
        client = MagicMock()
        client.list_connections.side_effect = RuntimeError('forbidden')
        with self.assertRaises(RuntimeError):
            add_connection(client, {'name': 'demo', 'type': 'Snowflake', 'params': {}})
        client.create_connection.assert_not_called()

    def test_create_once_and_read_back_without_save(self):
        client = MagicMock()
        client.list_connections.return_value = {}
        client.get_connection.return_value.get_settings.return_value.get_raw.return_value = {'type': 'Snowflake'}
        body = {'name': 'demo', 'type': 'Snowflake', 'params': {}, 'usableBy': 'ALLOWED', 'allowedGroups': ['administrators']}
        self.assertEqual(add_connection(client, body)['status'], 'created')
        self.assertEqual(client.create_connection.call_args.kwargs['allowed_groups'], ['administrators'])
        client.create_connection.assert_called_once()
        client.get_connection.return_value.get_settings.return_value.save.assert_not_called()
        client.get_connection.return_value.delete.assert_not_called()


class OfflineIntegrationTests(unittest.TestCase):
    def invoke(self, fail=False, cleanup_fail=False, wrapper=False, add=False, existing=False, prompt=False, from_env=False, env_value="prompt-secret-value", push=False, push_setup="containers", push_image=True):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            data = root / 'data'
            install = root / 'software'
            (data / 'bin').mkdir(parents=True)
            (data / 'lib/python').mkdir(parents=True)
            (install / 'python').mkdir(parents=True)
            (data / 'dss-version.json').write_text('{"product_version":"15.3.0-beta3"}')
            (data / 'bin/env-default.sh').write_text('export DKUINSTALLDIR="' + str(install) + '"\n')
            trace = root / 'trace'
            (data / 'bin/dsscli').write_text('#!' + sys.executable + '''
import json, os, sys
with open(os.environ['TEST_TRACE'], 'a') as f:
    f.write(sys.argv[1] + '\\n')
if sys.argv[1] == 'api-key-create':
    print('[INFO] Creating key')
    print(json.dumps([{'id':'offline-id','key':'offline-secret'}]))
else:
    sys.exit(int(os.environ.get('TEST_CLEANUP_FAIL', '0')))
''')
            (data / 'bin/dsscli').chmod(0o700)
            (data / 'bin/dku').write_text('#!' + sys.executable + '''
import os, sys
assert sys.argv[1:] == ['encrypt-password', 'prompt-secret-value']
with open(os.environ['TEST_TRACE'], 'a') as f:
    f.write('password-encrypted\\n')
print('e:AES:offline-encrypted')
''')
            (data / 'bin/dku').chmod(0o700)
            (install / 'python/dataikuapi.py').write_text('''
import os
class DSSClient:
    def __init__(self, url, key):
        assert url == 'http://localhost:12345'
        assert key == 'offline-secret'
    def list_connections(self):
        return {'dss-configure-demo-snowflake': {}} if os.environ.get('TEST_EXISTING') == '1' else {}
    def create_connection(self, **body):
        assert body['params']['password'] == ('e:AES:offline-encrypted' if os.environ.get('TEST_PROMPT') == '1' else '')
        with open(os.environ['TEST_TRACE'], 'a') as f:
            f.write('connection-created\\n')
    def get_connection(self, name):
        class Connection:
            def get_settings(self): return self
            def get_raw(self): return {'type': 'Snowflake'}
        return Connection()
    def get_general_settings(self):
        from types import SimpleNamespace
        build = {
            'name': 'default-image-build', 'imageBuilderType': 'DOCKER',
            'dockerBuilderConfig': {'pushConfigs': [{'repositoryURL': 'registry.example.com'}]},
        }
        raw = {}
        setup = os.environ['TEST_PUSH_SETUP']
        if setup in ('containers', 'incomplete'):
            raw['containerSettings'] = {
                'buildConfigs': [{**build, 'baseImageType': 'EXEC'}],
                'executionConfigs': [
                    {'name': 'k8s', 'type': 'KUBERNETES',
                     'imageBuildConfig': 'default-image-build' if setup == 'containers' else 'missing'},
                ],
            }
        elif setup == 'spark':
            raw['sparkSettings'] = {
                'sparkEnabled': True,
                'buildConfigs': [{**build, 'baseImageType': 'SPARK'}],
                'executionConfigs': [{'name': 'k8s-spark', 'imageBuildConfig': 'default-image-build',
                                      'kubernetesSettings': {'managedKubernetes': True}}],
            }
        return SimpleNamespace(get_raw=lambda: raw)
    def push_base_images(self):
        with open(os.environ['TEST_TRACE'], 'a') as f:
            f.write('push-submitted\\n')
        class Future:
            def wait_for_result(self):
                with open(os.environ['TEST_TRACE'], 'a') as f:
                    f.write('push-awaited\\n')
                if os.environ.get('TEST_API_FAIL') == '1':
                    raise RuntimeError('offline-secret')
                return {'detail': 'offline-secret'}
        return Future()
    def get_instance_info(self):
        if os.environ.get('TEST_API_FAIL') == '1':
            raise RuntimeError('offline-secret')
        return type('Info', (), {'raw': {'nodeType':'DESIGN'}})()
''')
            toolkit = root / 'toolkit'
            shutil.copytree(ROOT, toolkit,
                            ignore=shutil.ignore_patterns('.git', 'runtime', 'logs', '__pycache__', 'definitions', 'config.json'))
            config = toolkit / 'config.json'
            interpreter = sys.executable
            if wrapper:
                (data / 'bin/python').write_text('#!/bin/sh\nexec "' + sys.executable + '" "$@"\n')
                (data / 'bin/python').chmod(0o700)
                interpreter = None
            config.write_text(json.dumps({'data_dir': str(data), 'python': interpreter, 'port': 12345}))
            env = dict(os.environ, TEST_TRACE=str(trace), TEST_API_FAIL=str(int(fail)), TEST_CLEANUP_FAIL=str(int(cleanup_fail)), TEST_EXISTING=str(int(existing)), TEST_PROMPT=str(int(prompt or from_env)), PYTHONDONTWRITEBYTECODE='1')
            if push:
                (data / 'install.ini').write_text('[general]\ninstallid=offline\n')
                docker = data / 'bin/docker'
                docker.write_text('#!' + sys.executable + """
import json, os, sys
assert sys.argv[1:3] == ['image', 'ls']
if os.environ['TEST_PUSH_IMAGE'] == '1':
    prefix = 'spark' if os.environ['TEST_PUSH_SETUP'] == 'spark' else 'exec'
    print(json.dumps({'Repository': 'dku-' + prefix + '-base-offline', 'Tag': 'dss-15.3.0-beta3'}))
""")
                docker.chmod(0o700)
                env['PATH'] = str(docker.parent) + os.pathsep + env.get('PATH', '')
                env['TEST_PUSH_SETUP'] = push_setup
                env['TEST_PUSH_IMAGE'] = str(int(push_image))
            if from_env and env_value is not None:
                env['DSS_TEST_PASSWORD'] = env_value
            else:
                env.pop('DSS_TEST_PASSWORD', None)
            local = toolkit / 'definitions/connections'
            local.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(toolkit / 'examples/connections/example-snowflake.json', local / 'demo-snowflake.json')
            arguments = ['--push-base-images'] if push else ['--add-connection', 'demo-snowflake'] if add else ['--test']
            command = [sys.executable, str(toolkit / 'dss_configure.py'), *arguments]
            if from_env:
                command += ['--get-pass', 'DSS_TEST_PASSWORD']
            if prompt:
                # Fake hidden terminal input in this offline subprocess only.
                command = [sys.executable, '-c',
                           'import sys; sys.dont_write_bytecode=True; sys.path.insert(0, sys.argv.pop(1)); import dss_configure.lib.passwords; dss_configure.lib.passwords.getpass.getpass = lambda _: "prompt-secret-value"; from dss_configure import cli; sys.exit(cli.main())',
                           str(toolkit / 'src'), *arguments, '--pass']
            result = subprocess.run(command, capture_output=True, text=True, env=env, cwd=root)
            log_messages = [line for line in result.stderr.splitlines() if line.startswith('Run log: ')]
            self.assertEqual(len(log_messages), 1, result.stderr)
            log_path = log_messages[0][len('Run log: '):]
            self.assertEqual(Path(log_path).parent.resolve(), (toolkit / 'runtime/logs').resolve())
            logs = Path(log_path).read_text()
            self.assertNotIn('offline-secret', logs)
            self.assertNotIn('prompt-secret-value', logs + result.stdout + result.stderr)
            self.assertNotIn('e:AES:offline-encrypted', logs + result.stdout + result.stderr)
            self.assertEqual((local / 'demo-snowflake.json').read_bytes(),
                             (toolkit / 'examples/connections/example-snowflake.json').read_bytes())
            self.assertEqual(Path(log_path).stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(log_path).parent.stat().st_mode & 0o777, 0o700)
            events = [json.loads(line) for line in logs.splitlines()]
            self.assertEqual(sum(e['event'] == 'invocation' for e in events), 2 if wrapper else 1)
            self.assertEqual(events[-1]['event'], 'exit')
            self.assertEqual(events[-1]['status'], result.returncode)
            if not cleanup_fail:
                self.assertTrue(any(e['event'] == 'key_deleted' for e in events))
            if fail:
                error = next(e for e in events if e['event'] == 'error')
                self.assertEqual(error['stage'], 'base image push completion' if push else 'instance information request')
                self.assertEqual(error['error_type'], 'RuntimeError')
                self.assertTrue(error['frames'])
            return result, trace.read_text().splitlines()

    def test_environment_password_encrypts_without_terminal(self):
        result, trace = self.invoke(add=True, from_env=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(trace, ['api-key-create', 'password-encrypted', 'connection-created', 'api-key-delete'])

    def test_environment_password_survives_dss_python_relaunch(self):
        result, trace = self.invoke(add=True, from_env=True, wrapper=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(trace, ['api-key-create', 'password-encrypted', 'connection-created', 'api-key-delete'])

    def test_missing_or_empty_env_password_leaves_connection_uncreated(self):
        for value in [None, '']:
            with self.subTest(value=value):
                result, trace = self.invoke(add=True, from_env=True, env_value=value)
                self.assertEqual(result.returncode, 1)
                self.assertIn('missing or empty', result.stderr)
                self.assertEqual(trace, ['api-key-create', 'api-key-delete'])

    def test_prompt_encrypt_create_and_cleanup_end_to_end(self):
        result, trace = self.invoke(add=True, prompt=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(trace, ['api-key-create', 'password-encrypted', 'connection-created', 'api-key-delete'])

    def test_existing_connection_does_not_prompt_or_encrypt(self):
        result, trace = self.invoke(add=True, prompt=True, existing=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "already_exists")
        self.assertEqual(trace, ['api-key-create', 'api-key-delete'])

    def test_create_connection_end_to_end_and_cleanup(self):
        result, trace = self.invoke(add=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['connection'], 'dss-configure-demo-snowflake')
        self.assertEqual(trace, ['api-key-create', 'connection-created', 'api-key-delete'])

    def test_existing_connection_end_to_end_is_unchanged(self):
        result, trace = self.invoke(add=True, existing=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "already_exists")
        self.assertEqual(trace, ['api-key-create', 'api-key-delete'])

    def test_push_waits_for_completion_before_revoking_key(self):
        for setup in ('containers', 'spark'):
            with self.subTest(setup=setup):
                result, trace = self.invoke(push=True, push_setup=setup)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), {'status': 'completed'})
                self.assertEqual(trace, ['api-key-create', 'push-submitted', 'push-awaited', 'api-key-delete'])

    def test_push_does_not_submit_without_configured_runtime_and_its_image(self):
        for setup, image, reason in (
            ('none', True, 'Configure at least one'),
            ('incomplete', True, 'Configure at least one'),
            ('spark', False, 'Required local Docker base image not found'),
        ):
            with self.subTest(setup=setup, image=image):
                result, trace = self.invoke(push=True, push_setup=setup, push_image=image)
                self.assertEqual(result.returncode, 1)
                self.assertIn(reason, result.stderr)
                self.assertEqual(trace, ['api-key-create', 'api-key-delete'])

    def test_push_failure_revokes_key_and_suppresses_raw_details(self):
        result, trace = self.invoke(push=True, fail=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertIn('base image push completion failed', result.stderr)
        self.assertNotIn('offline-secret', result.stderr)
        self.assertEqual(trace, ['api-key-create', 'push-submitted', 'push-awaited', 'api-key-delete'])

    def test_full_cli_discovery_key_client_info_cleanup(self):
        result, trace = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'nodeType': 'DESIGN'})
        self.assertEqual(trace, ['api-key-create', 'api-key-delete'])
        self.assertNotIn('offline-secret', result.stdout + result.stderr)

    def test_dss_wrapper_relaunch_completes_once(self):
        result, trace = self.invoke(wrapper=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'nodeType': 'DESIGN'})
        self.assertEqual(trace, ['api-key-create', 'api-key-delete'])

    def test_api_failure_still_revokes_and_does_not_leak(self):
        result, trace = self.invoke(fail=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(trace, ['api-key-create', 'api-key-delete'])
        self.assertNotIn('offline-secret', result.stdout + result.stderr)

    def test_cleanup_failure_suppresses_success(self):
        result, trace = self.invoke(cleanup_fail=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertIn('offline-id', result.stderr)
        self.assertNotIn('offline-secret', result.stderr)


if __name__ == '__main__':
    unittest.main()
