"""Offline tests only: fake dsscli and SDK, no DSS or credentials required."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import dss_configure
from lib.auth import parse_key, temporary_admin_key
from lib.config import Config, ConfigureError, load_config
from tasks.connections import clone_connection
from lib.runlog import redact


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


class CloneTests(unittest.TestCase):
    def test_existing_target_never_written(self):
        client = MagicMock()
        client.list_connections.return_value = {'source': {}, 'target': {}}
        with self.assertRaisesRegex(ConfigureError, 'already exists'):
            clone_connection(client, 'source', 'target')
        client.create_connection.assert_not_called()

    def test_clone_preserves_restrictions_and_identity(self):
        client = MagicMock()
        client.list_connections.return_value = {'source': {}}
        source = {'name': 'source', 'type': 'Snowflake', 'params': {'password': 'encrypted-test'},
                  'usableBy': 'ALLOWED', 'allowedGroups': ['analysts'], 'creationTag': {'id': 'old'},
                  'detailsReadability': {'readableBy': 'NONE'}}
        target = {'name': 'target', 'creationTag': {'id': 'new'}}
        client.get_connection.return_value.get_settings.return_value.get_raw.side_effect = [source, {**source, 'name': 'target'}]
        settings = client.create_connection.return_value.get_settings.return_value
        settings.get_raw.return_value = target
        result = clone_connection(client, 'source', 'target')
        self.assertEqual(result['status'], 'cloned')
        self.assertEqual(target['name'], 'target')
        self.assertEqual(target['creationTag']['id'], 'new')
        self.assertEqual(target['detailsReadability'], source['detailsReadability'])
        self.assertEqual(client.create_connection.call_args.kwargs['allowed_groups'], ['analysts'])
        self.assertEqual(source['name'], 'source')
        settings.save.assert_called_once()

    def test_partial_clone_reported_without_deleting(self):
        client = MagicMock()
        client.list_connections.return_value = {'source': {}}
        client.get_connection.return_value.get_settings.return_value.get_raw.return_value = {'type': 'Filesystem'}
        client.create_connection.return_value.get_settings.side_effect = RuntimeError('secret-data')
        with self.assertRaisesRegex(ConfigureError, 'was created') as error:
            clone_connection(client, 'source', 'new')
        self.assertNotIn('secret-data', str(error.exception))
        client.create_connection.return_value.delete.assert_not_called()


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


class OfflineIntegrationTests(unittest.TestCase):
    def invoke(self, fail=False, cleanup_fail=False, wrapper=False):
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
    def get_instance_info(self):
        if os.environ.get('TEST_API_FAIL') == '1':
            raise RuntimeError('offline-secret')
        return type('Info', (), {'raw': {'nodeType':'DESIGN'}})()
''')
            config = root / 'config.json'
            interpreter = sys.executable
            if wrapper:
                (data / 'bin/python').write_text('#!/bin/sh\nexec "' + sys.executable + '" "$@"\n')
                (data / 'bin/python').chmod(0o700)
                interpreter = None
            config.write_text(json.dumps({'data_dir': str(data), 'python': interpreter, 'port': 12345}))
            env = dict(os.environ, TEST_TRACE=str(trace), TEST_API_FAIL=str(int(fail)), TEST_CLEANUP_FAIL=str(int(cleanup_fail)), PYTHONDONTWRITEBYTECODE='1')
            result = subprocess.run([sys.executable, str(Path(dss_configure.__file__)), '--config', str(config), '--test'], capture_output=True, text=True, env=env)
            log_path = next(line[len('Run log: '):] for line in result.stderr.splitlines() if line.startswith('Run log: '))
            logs = Path(log_path).read_text()
            self.assertNotIn('offline-secret', logs)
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
