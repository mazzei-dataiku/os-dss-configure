"""Offline messaging creation, credential handling, and key lifecycle checks."""
from tests import ROOT
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
import os
import subprocess
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from dss_configure import cli as dss_configure
from dss_configure.lib.config import Config, ConfigureError
from dss_configure.lib.runlog import RunLog
from dss_configure.tasks.messaging_channels import add_channel, load_channel, prompt_channel_credential



class MessagingTests(unittest.TestCase):
    def setUp(self):
        self.body = json.loads((ROOT / 'examples/messaging_channels/example-smtp.json').read_text())
        self.client = MagicMock(spec=['list_messaging_channels', 'create_messaging_channel', 'get_messaging_channel'])
        self.client.list_messaging_channels.return_value = []
        self.channel = MagicMock(spec=['id', 'type', 'get_settings', 'delete', 'send', 'set_permissions'])
        self.channel.id = self.body['channel_id']
        self.channel.type = 'smtp'
        self.channel.get_settings.return_value.get_raw.return_value = deepcopy(self.body['channel_configuration'])
        self.client.get_messaging_channel.return_value = self.channel

    def test_examples_load_and_file_selection_uses_id_inside_json(self):
        for name in ['smtp', 'ses', 'teams', 'slack']:
            body = load_channel('example-' + name, ROOT / 'examples/messaging_channels')
            self.assertEqual(body['channel_id'], 'dss-configure-demo-' + name)

    def test_create_exact_payload_verify_without_sending_or_saving(self):
        result = add_channel(self.client, self.body)
        self.client.create_messaging_channel.assert_called_once_with(**self.body)
        self.assertEqual(result, {'status': 'created', 'channel_id': self.body['channel_id'], 'type': 'smtp'})
        self.client.get_messaging_channel.assert_called_once_with(self.body['channel_id'])
        self.channel.send.assert_not_called()
        self.channel.delete.assert_not_called()
        self.channel.set_permissions.assert_not_called()
        self.channel.get_settings.return_value.save.assert_not_called()

    def test_existing_id_refused_before_prompt(self):
        self.client.list_messaging_channels.return_value = [SimpleNamespace(id=self.body['channel_id'])]
        provider = MagicMock()
        with self.assertRaisesRegex(ConfigureError, 'already exists'):
            add_channel(self.client, self.body, provider)
        provider.assert_not_called()
        self.client.create_messaging_channel.assert_not_called()
        self.client.get_messaging_channel.assert_not_called()

    def test_list_failure_is_not_absence(self):
        self.client.list_messaging_channels.side_effect = RuntimeError('private-error')
        with self.assertRaises(RuntimeError):
            add_channel(self.client, self.body)
        self.client.create_messaging_channel.assert_not_called()

    def test_uncertain_creation_is_not_retried_or_deleted(self):
        self.client.create_messaging_channel.side_effect = TimeoutError('smtp-secret')
        with self.assertRaisesRegex(ConfigureError, 'server may have accepted') as error:
            add_channel(self.client, self.body)
        self.assertNotIn('smtp-secret', str(error.exception))
        self.client.create_messaging_channel.assert_called_once()
        self.client.get_messaging_channel.assert_not_called()
        self.channel.delete.assert_not_called()

    def test_readback_failures_leave_created_channel(self):
        for failure in ['exception', 'id', 'type', 'settings']:
            with self.subTest(failure=failure):
                self.setUp()
                if failure == 'exception':
                    self.channel.get_settings.side_effect = RuntimeError('private-error')
                elif failure == 'id':
                    self.channel.id = 'wrong'
                elif failure == 'type':
                    self.channel.type = 'slack'
                else:
                    self.channel.get_settings.return_value.get_raw.return_value['host'] = 'wrong'
                with self.assertRaisesRegex(ConfigureError, 'read-back verification failed'):
                    add_channel(self.client, self.body)
                self.client.create_messaging_channel.assert_called_once()
                self.channel.delete.assert_not_called()

    def test_credentials_override_for_each_type_without_mutating_definition(self):
        for example, field in [('smtp', 'password'), ('ses', 'secretKey'), ('teams', 'webhookUrl'), ('slack', 'webhookUrl')]:
            with self.subTest(example=example):
                body = load_channel('example-' + example, ROOT / 'examples/messaging_channels')
                before = deepcopy(body)
                self.channel.id = body['channel_id']
                self.channel.type = body['channel_type']
                self.channel.get_settings.return_value.get_raw.return_value = deepcopy(body['channel_configuration'])
                result = add_channel(self.client, body, lambda: 'private-value')
                self.assertEqual(self.client.create_messaging_channel.call_args.kwargs['channel_configuration'][field], 'private-value')
                self.assertEqual(body, before)
                self.assertNotIn('private-value', json.dumps(result))

    def test_password_provider_failure_prevents_creation(self):
        provider = MagicMock(side_effect=ConfigureError('missing credential'))
        with self.assertRaises(ConfigureError):
            add_channel(self.client, self.body, provider)
        self.client.create_messaging_channel.assert_not_called()

    def test_invalid_json_schema_rejected(self):
        cases = [[], {}, {**self.body, 'extra': True}, {**self.body, 'channel_id': ''},
                 {**self.body, 'channel_type': 'shell'}, {**self.body, 'channel_type': []}, {**self.body, 'channel_configuration': []}]
        for field, value in [('host', ''), ('port', True), ('port', 0), ('port', 65536), ('port', '587'),
                             ('useTLS', 'true'), ('useSSL', 0), ('useCurrentUserAsSender', None), ('password', None), ('authorizedDomain', [])]:
            body = deepcopy(self.body)
            body['channel_configuration'][field] = value
            cases.append(body)
        for body in cases:
            with self.subTest(body=body), tempfile.TemporaryDirectory() as root:
                (Path(root) / 'bad.json').write_text(json.dumps(body))
                with self.assertRaises(ConfigureError):
                    load_channel('bad', root)

    def test_invalid_webhook_configuration_rejected(self):
        for example, field, value in [('teams', 'webhookType', 'invalid'), ('teams', 'useProxy', 'false'),
                                      ('slack', 'mode', 'API'), ('slack', 'webhookUrl', 123)]:
            body = load_channel('example-' + example, ROOT / 'examples/messaging_channels')
            body['channel_configuration'][field] = value
            with tempfile.TemporaryDirectory() as root:
                (Path(root) / 'bad.json').write_text(json.dumps(body))
                with self.assertRaises(ConfigureError):
                    load_channel('bad', root)

    def test_traversal_rejected(self):
        with self.assertRaises(ConfigureError):
            load_channel('../outside', '/tmp')

    def test_hidden_prompts_and_empty_or_nonterminal_rejected(self):
        for channel_type, label in [('smtp', 'SMTP password: '), ('aws-ses-mail', 'AWS SES secret key: '), ('slack', 'Slack webhook URL: '), ('msft-teams', 'Teams webhook URL: ')]:
            with patch('dss_configure.tasks.messaging_channels.getpass.getpass', return_value='private-value') as prompt:
                self.assertEqual(prompt_channel_credential(channel_type), 'private-value')
                prompt.assert_called_once_with(label)
        for value in ['', EOFError()]:
            with patch('dss_configure.tasks.messaging_channels.getpass.getpass') as prompt:
                if isinstance(value, Exception):
                    prompt.side_effect = value
                else:
                    prompt.return_value = value
                with self.assertRaises(ConfigureError):
                    prompt_channel_credential('smtp')

    def invoke(self, extra=(), failure=None, cleanup_failure=False):
        args = dss_configure.build_parser().parse_args(['--add-messaging-channel', 'my-smtp', *extra])
        @contextmanager
        def fake_client(*unused):
            yield self.client
        if failure == 'create':
            self.client.create_messaging_channel.side_effect = RuntimeError('private-value')
        elif failure == 'list':
            self.client.list_messaging_channels.side_effect = RuntimeError('private-value')
        stdout, stderr = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'channel.json'
            path.write_text(json.dumps(self.body))
            before = path.read_bytes()
            with patch('dss_configure.cli.definition_file', return_value=path), patch('dss_configure.lib.passwords.subprocess.run', return_value=subprocess.CompletedProcess([], 1 if failure == 'encryption' else 0, 'e:AES:test-encrypted', 'private-value')) as encrypt, patch.dict(os.environ, {'DSS_TEST_SMTP': 'private-value'}, clear=False), patch('dss_configure.cli.load_config', return_value=Config(Path('/unused'))), patch('dss_configure.cli.load_channel', return_value=self.body), patch('dss_configure.cli.bootstrap', return_value={}), patch('dss_configure.cli.api_client', fake_client), patch('dss_configure.cli.prompt_channel_credential', return_value='private-value'), patch('dss_configure.lib.auth.run_dsscli', side_effect=['[{"id":"temp-id","key":"fake-key"}]', ConfigureError('cleanup failed') if cleanup_failure else '']) as cli, redirect_stdout(stdout), redirect_stderr(stderr):
                log = RunLog(root, ['--add-messaging-channel', 'my-smtp', *extra])
                try:
                    status = dss_configure.run(args, log)
                finally:
                    log.close()
                logs = log.path.read_text()
                self.saved_bytes = path.read_bytes()
                self.before_bytes = before
                self.saved_mode = path.stat().st_mode & 0o777
                self.encryption_calls = encrypt.call_args_list
            self.assertEqual(cli.call_args.args[1], ['api-key-delete', 'temp-id'])
        self.assertNotIn('private-value', stdout.getvalue() + stderr.getvalue() + logs)
        self.assertNotIn('e:AES:test-encrypted', stdout.getvalue() + stderr.getvalue() + logs)
        return status, stdout.getvalue()

    def test_cli_success_prompt_environment_and_key_cleanup(self):
        for extra in [(), ('--pass',), ('--get-pass', 'DSS_TEST_SMTP')]:
            with self.subTest(extra=extra):
                self.setUp()
                status, stdout = self.invoke(extra)
                self.assertEqual(status, 0)
                self.assertEqual(json.loads(stdout)['status'], 'created')

    def test_cli_cleans_key_after_list_and_create_failures(self):
        for failure in ['list', 'create']:
            with self.subTest(failure=failure):
                self.setUp()
                self.assertEqual(self.invoke(failure=failure)[0], 1)

    def test_cleanup_failure_does_not_report_success(self):
        status, stdout = self.invoke(cleanup_failure=True)
        self.assertEqual(status, 1)
        self.assertEqual(stdout, '')

    def test_bad_definition_fails_before_bootstrap_and_key_creation(self):
        args = dss_configure.build_parser().parse_args(['--add-messaging-channel', 'bad'])
        with patch('dss_configure.cli.load_config', return_value=Config(Path('/unused'))), patch('dss_configure.cli.load_channel', side_effect=ConfigureError('bad definition')), patch('dss_configure.cli.bootstrap') as bootstrap, patch('dss_configure.cli.temporary_admin_key') as key, redirect_stderr(io.StringIO()):
            self.assertEqual(dss_configure.run(args, MagicMock()), 1)
        bootstrap.assert_not_called()
        key.assert_not_called()

    def test_missing_environment_credential_cleans_key_without_create(self):
        with patch.dict(os.environ, {}, clear=True):
            status, _ = self.invoke(('--get-pass', 'MISSING_MESSAGING_TEST_CREDENTIAL'))
        self.assertEqual(status, 1)
        self.client.create_messaging_channel.assert_not_called()

    def test_prompt_rejects_fallback_that_would_echo_secret(self):
        import getpass
        import warnings
        def echo_fallback(*unused):
            warnings.warn('terminal unavailable', getpass.GetPassWarning)
            return 'private-value'
        with patch('dss_configure.tasks.messaging_channels.getpass.getpass', echo_fallback), self.assertRaises(ConfigureError):
            prompt_channel_credential('slack')

    def test_task_leaves_file_management_to_credential_callback(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'local.json'
            path.write_text(json.dumps(self.body))
            before = path.read_bytes()
            body = load_channel('local', root)
            add_channel(self.client, body, lambda: 'private-value')
            self.assertEqual(path.read_bytes(), before)

    def test_cli_both_flags_encrypt_save_correct_field_and_create_with_ciphertext(self):
        for kind, field in [('smtp', 'password'), ('ses', 'secretKey'), ('teams', 'webhookUrl'), ('slack', 'webhookUrl')]:
            for extra in [('--pass',), ('--get-pass', 'DSS_TEST_SMTP')]:
                with self.subTest(kind=kind, extra=extra):
                    self.setUp()
                    self.body = load_channel('example-' + kind, ROOT / 'examples/messaging_channels')
                    before = deepcopy(self.body)
                    self.channel.id = self.body['channel_id']
                    self.channel.type = self.body['channel_type']
                    self.channel.get_settings.return_value.get_raw.return_value = deepcopy(self.body['channel_configuration'])
                    self.assertEqual(self.invoke(extra)[0], 0)
                    before['channel_configuration'][field] = 'e:AES:test-encrypted'
                    self.assertEqual(json.loads(self.saved_bytes), before)
                    self.assertEqual(self.saved_mode, 0o600)
                    self.assertNotIn(b'private-value', self.saved_bytes)
                    self.assertEqual(self.client.create_messaging_channel.call_args.kwargs['channel_configuration'][field], 'e:AES:test-encrypted')
                    self.assertEqual(self.encryption_calls[0].args[0], ['/unused/bin/dku', 'encrypt-password', 'private-value'])

    def test_no_flag_does_not_encrypt_or_rewrite_json(self):
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.saved_bytes, self.before_bytes)
        self.assertEqual(self.encryption_calls, [])

    def test_existing_channel_refused_without_encryption_or_save(self):
        self.client.list_messaging_channels.return_value = [SimpleNamespace(id=self.body['channel_id'])]
        self.assertEqual(self.invoke(('--pass',))[0], 1)
        self.assertEqual(self.saved_bytes, self.before_bytes)
        self.assertEqual(self.encryption_calls, [])
        self.client.create_messaging_channel.assert_not_called()

    def test_encryption_failure_leaves_file_and_channel_unchanged_and_cleans_key(self):
        self.assertEqual(self.invoke(('--pass',), failure='encryption')[0], 1)
        self.assertEqual(self.saved_bytes, self.before_bytes)
        self.client.create_messaging_channel.assert_not_called()

    def test_create_failure_retains_saved_ciphertext_for_retry(self):
        self.assertEqual(self.invoke(('--pass',), failure='create')[0], 1)
        self.assertEqual(json.loads(self.saved_bytes)['channel_configuration']['password'], 'e:AES:test-encrypted')

    def test_save_failure_prevents_creation_and_cleans_key(self):
        with patch('dss_configure.lib.passwords.os.replace', side_effect=PermissionError()):
            self.assertEqual(self.invoke(('--pass',))[0], 1)
        self.assertEqual(self.saved_bytes, self.before_bytes)
        self.client.create_messaging_channel.assert_not_called()

    def test_concurrent_json_change_during_encryption_is_preserved(self):
        from dss_configure.lib.passwords import prompt_encrypt_save
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'channel.json'
            path.write_text(json.dumps(self.body))
            changed = deepcopy(self.body)
            changed['channel_id'] = 'operator-edit'
            def encrypt(*args, **kwargs):
                path.write_text(json.dumps(changed))
                return subprocess.CompletedProcess([], 0, 'e:AES:test-encrypted', '')
            with patch('dss_configure.lib.passwords.subprocess.run', side_effect=encrypt), self.assertRaisesRegex(ConfigureError, 'changed'):
                prompt_encrypt_save(Config(Path('/unused')), path, self.body, password='private-value', section='channel_configuration', field='password', identity_fields=('channel_id', 'channel_type'))
            self.assertEqual(json.loads(path.read_text()), changed)
            self.assertEqual(list(Path(root).glob('.password-*')), [])
            self.assertEqual(self.body['channel_configuration']['password'], '')

    def test_existing_ciphertext_reused_as_is_without_flags(self):
        for kind, field in [('smtp', 'password'), ('ses', 'secretKey'), ('teams', 'webhookUrl'), ('slack', 'webhookUrl')]:
            with self.subTest(kind=kind):
                self.setUp()
                self.body = load_channel('example-' + kind, ROOT / 'examples/messaging_channels')
                self.body['channel_configuration'][field] = 'e:AES:existing-instance-value'
                self.channel.id = self.body['channel_id']
                self.channel.type = self.body['channel_type']
                self.channel.get_settings.return_value.get_raw.return_value = deepcopy(self.body['channel_configuration'])
                self.assertEqual(self.invoke()[0], 0)
                self.assertEqual(self.saved_bytes, self.before_bytes)
                self.assertEqual(self.encryption_calls, [])
                self.assertEqual(self.client.create_messaging_channel.call_args.kwargs['channel_configuration'][field], 'e:AES:existing-instance-value')

    def ses(self):
        self.body = load_channel('example-ses', ROOT / 'examples/messaging_channels')
        self.channel.id = self.body['channel_id']
        self.channel.type = 'aws-ses-mail'
        self.channel.get_settings.return_value.get_raw.return_value = deepcopy(self.body['channel_configuration'])

    def test_ses_masked_credentials_do_not_fail_readback(self):
        self.ses()
        self.body['channel_configuration']['secretKey'] = 'e:AES:input-ciphertext'
        saved = self.channel.get_settings.return_value.get_raw.return_value
        saved['secretKey'] = 'e:AES:different-server-ciphertext'
        saved['accessKey'] = '[REDACTED]'
        result = add_channel(self.client, self.body)
        self.assertEqual(result['type'], 'aws-ses-mail')
        self.client.create_messaging_channel.assert_called_once_with(**self.body)
        self.channel.send.assert_not_called()
        self.channel.set_permissions.assert_not_called()
        self.channel.delete.assert_not_called()

    def test_ses_invalid_configuration_stops_during_definition_loading(self):
        self.ses()
        invalid = [('accessKey', ''), ('accessKey', None), ('regionOrEndpoint', ''),
                   ('regionOrEndpoint', []), ('secretKey', 12), ('useCurrentUserAsSender', 'true'),
                   ('sender', 3), ('authorizedDomain', ['example.com'])]
        for field, value in invalid:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as root:
                body = deepcopy(self.body)
                body['channel_configuration'][field] = value
                (Path(root) / 'ses.json').write_text(json.dumps(body))
                with self.assertRaises(ConfigureError):
                    load_channel('ses', root)

    def test_ses_create_failure_retains_encrypted_secret_and_cleans_key(self):
        self.ses()
        self.assertEqual(self.invoke(('--get-pass', 'DSS_TEST_SMTP'), failure='create')[0], 1)
        self.assertEqual(json.loads(self.saved_bytes)['channel_configuration']['secretKey'], 'e:AES:test-encrypted')
        self.client.create_messaging_channel.assert_called_once()
        self.channel.delete.assert_not_called()

    def test_ses_existing_id_does_not_prompt_encrypt_or_rewrite_json(self):
        self.ses()
        self.client.list_messaging_channels.return_value = [SimpleNamespace(id=self.body['channel_id'])]
        self.assertEqual(self.invoke(('--pass',))[0], 1)
        self.assertEqual(self.encryption_calls, [])
        self.assertEqual(self.saved_bytes, self.before_bytes)
        self.client.create_messaging_channel.assert_not_called()
