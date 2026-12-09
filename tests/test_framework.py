"""Offline tests only: fake dsscli and SDK, no DSS or credentials required."""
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

import dss_configure
from lib.auth import parse_key, temporary_admin_key
from lib.config import Config, ConfigureError, load_config
from lib.runlog import redact
from tasks.connections import add_connection, load_connection


class HelpTests(unittest.TestCase):
    def test_no_arguments_shows_help_without_logging_or_api(self):
        with patch('dss_configure.RunLog') as log, patch('dss_configure.bootstrap') as runtime:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(dss_configure.main([]), 0)
            self.assertIn('usage:', output.getvalue())
            log.assert_not_called()
            runtime.assert_not_called()

    def test_help_does_not_create_logs(self):
        for flag in ['-h', '--help']:
            with self.subTest(flag=flag), patch('dss_configure.RunLog') as log:
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as error:
                    dss_configure.main([flag])
                self.assertEqual(error.exception.code, 0)
                log.assert_not_called()

    def test_invalid_arguments_do_not_create_logs(self):
        with patch('dss_configure.RunLog') as log:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                dss_configure.main(['--unknown'])
            self.assertEqual(error.exception.code, 2)
            log.assert_not_called()


class RemovedOptionsTests(unittest.TestCase):
    def test_removed_options_fail_before_logging(self):
        for argv in [['--config', '/tmp/other.json', '--test'], ['--clone-connection', 'source', 'target']]:
            with self.subTest(argv=argv), patch('dss_configure.RunLog') as log:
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
        with patch('lib.auth.run_dsscli', side_effect=['[{"id":"test-id","key":"fake-value"}]', '']) as run:
            with self.assertRaisesRegex(RuntimeError, 'task failed'):
                with temporary_admin_key(Config(Path('/unused'))) as key:
                    self.assertEqual(key, 'fake-value')
                    raise RuntimeError('task failed')
        self.assertEqual(run.call_args.args[1], ['api-key-delete', 'test-id'])

    def test_cleanup_when_key_value_missing(self):
        with patch('lib.auth.run_dsscli', side_effect=['[{"id":"test-id"}]', '']) as run:
            with self.assertRaises(ConfigureError):
                with temporary_admin_key(Config(Path('/unused'))):
                    self.fail('must not execute')
        self.assertEqual(run.call_count, 2)

    def test_cleanup_failure_is_failure(self):
        with patch('lib.auth.run_dsscli', side_effect=['[{"id":"test-id","key":"fake-value"}]', ConfigureError('failed')]):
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


class ConnectionTests(unittest.TestCase):
    def test_demo_load_resolves_only_explicit_env_references(self):
        with patch.dict(os.environ, DSS_DEMO_SNOWFLAKE_PASSWORD='private-demo'):
            body = load_connection('dss-configure-demo-snowflake', Path(dss_configure.__file__).parent / 'definitions/connections')
        self.assertEqual(body['params']['password'], 'private-demo')
        self.assertEqual(body['params']['namingRule']['tableNameDatasetNamePrefix'], '${projectKey}_')

    def test_missing_secret_stops_before_dss(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(ConfigureError):
            load_connection('dss-configure-demo-snowflake', Path(dss_configure.__file__).parent / 'definitions/connections')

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

    def test_encrypted_export_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / 'entry.json').write_text(json.dumps({'name': 'demo', 'type': 'Snowflake', 'params': {'password': 'e:AES:example'}}))
            with self.assertRaisesRegex(ConfigureError, 'encrypted'):
                load_connection('entry', root)

    def test_existing_never_created_modified_or_deleted(self):
        client = MagicMock()
        client.list_connections.return_value = {'demo': {}}
        with self.assertRaisesRegex(ConfigureError, 'already exists'):
            add_connection(client, {'name': 'demo', 'type': 'Snowflake', 'params': {}})
        client.create_connection.assert_not_called()
        client.get_connection.assert_not_called()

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
    def invoke(self, fail=False, cleanup_fail=False, wrapper=False, add=False, existing=False):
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
            (install / 'python/dataikuapi.py').write_text('''
import os
class DSSClient:
    def __init__(self, url, key):
        assert url == 'http://localhost:12345'
        assert key == 'offline-secret'
    def list_connections(self):
        return {'dss-configure-demo-snowflake': {}} if os.environ.get('TEST_EXISTING') == '1' else {}
    def create_connection(self, **body):
        assert body['params']['password'] == 'connection-password-must-not-leak'
        with open(os.environ['TEST_TRACE'], 'a') as f:
            f.write('connection-created\\n')
    def get_connection(self, name):
        class Connection:
            def get_settings(self): return self
            def get_raw(self): return {'type': 'Snowflake'}
        return Connection()
    def get_instance_info(self):
        if os.environ.get('TEST_API_FAIL') == '1':
            raise RuntimeError('offline-secret')
        return type('Info', (), {'raw': {'nodeType':'DESIGN'}})()
''')
            toolkit = root / 'toolkit'
            shutil.copytree(Path(dss_configure.__file__).parent, toolkit,
                            ignore=shutil.ignore_patterns('.git', 'logs', '__pycache__', 'config.json'))
            config = toolkit / 'config.json'
            interpreter = sys.executable
            if wrapper:
                (data / 'bin/python').write_text('#!/bin/sh\nexec "' + sys.executable + '" "$@"\n')
                (data / 'bin/python').chmod(0o700)
                interpreter = None
            config.write_text(json.dumps({'data_dir': str(data), 'python': interpreter, 'port': 12345}))
            env = dict(os.environ, TEST_TRACE=str(trace), TEST_API_FAIL=str(int(fail)), TEST_CLEANUP_FAIL=str(int(cleanup_fail)), TEST_EXISTING=str(int(existing)), DSS_DEMO_SNOWFLAKE_PASSWORD='connection-password-must-not-leak', PYTHONDONTWRITEBYTECODE='1')
            arguments = ['--add-connection', 'dss-configure-demo-snowflake'] if add else ['--test']
            result = subprocess.run([sys.executable, str(toolkit / 'dss_configure.py'), *arguments], capture_output=True, text=True, env=env)
            log_messages = [line for line in result.stderr.splitlines() if line.startswith('Run log: ')]
            self.assertEqual(len(log_messages), 1, result.stderr)
            log_path = log_messages[0][len('Run log: '):]
            logs = Path(log_path).read_text()
            self.assertNotIn('offline-secret', logs)
            self.assertNotIn('connection-password-must-not-leak', logs + result.stdout + result.stderr)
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
                self.assertEqual(error['stage'], 'instance information request')
                self.assertEqual(error['error_type'], 'RuntimeError')
                self.assertTrue(error['frames'])
            return result, trace.read_text().splitlines()

    def test_create_connection_end_to_end_and_cleanup(self):
        result, trace = self.invoke(add=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['connection'], 'dss-configure-demo-snowflake')
        self.assertEqual(trace, ['api-key-create', 'connection-created', 'api-key-delete'])

    def test_existing_connection_end_to_end_is_unchanged(self):
        result, trace = self.invoke(add=True, existing=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('already exists', result.stderr)
        self.assertEqual(trace, ['api-key-create', 'api-key-delete'])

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
