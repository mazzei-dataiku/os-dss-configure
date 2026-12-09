"""Interactive configuration tests with temporary files; no DSS calls."""
from tests import ROOT
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dss_configure.lib.config import ConfigureError
from dss_configure.setup_config import configure, save_config


class SetupConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'config.json'
        self.example = json.loads((Path(__file__).resolve().parents[1] / 'examples/config.example.json').read_text())
        (self.root / 'examples').mkdir()
        (self.root / 'examples/config.example.json').write_text(json.dumps(self.example))
        self.output = []

    def save_current(self, current):
        self.path.write_text(json.dumps(current, indent=4) + '\n')
        return self.path.read_bytes()

    def ask(self, answers=None, save='yes'):
        answers = answers or {}
        def respond(prompt):
            self.output.append(prompt)
            if prompt.startswith('Save config.json?'):
                return save
            return next((answer for field, answer in answers.items() if prompt.startswith(field + ' [')), '')
        return respond

    def test_new_config_prompts_nested_values_and_validates_types(self):
        configure(self.root, self.ask({'port': '10000', 'mus.auto_create_users': 'no',
                                      'mus.allowed_user_groups': '["analysts"]',
                                      'cgroups.memory_limit': '12g'}), self.output.append)
        data = json.loads(self.path.read_text())
        self.assertEqual(data['port'], 10000)
        self.assertIs(data['mus']['auto_create_users'], False)
        self.assertEqual(data['mus']['allowed_user_groups'], ['analysts'])
        self.assertEqual(data['cgroups']['memory_limit'], '12g')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(any('NEW; example' in line for line in self.output))
        self.assertFalse(list(self.root.glob('config.json.backup-*')))

    def test_upgrade_preserves_port_advanced_fields_and_backs_up_exact_original(self):
        old = {'data_dir': '/custom/dss', 'port': 10000, 'python_paths': ['/extra/python'],
               'mus': {'allowed_user_groups': ['custom'], 'auto_created_users_group': 'custom'}}
        original = self.save_current(old)
        configure(self.root, self.ask(), self.output.append)
        new = json.loads(self.path.read_text())
        self.assertEqual(new['port'], 10000)
        self.assertEqual(new['python_paths'], ['/extra/python'])
        self.assertEqual(new['mus']['allowed_user_groups'], ['custom'])
        self.assertIn('memory_limit', new['cgroups'])
        backup, = self.root.glob('config.json.backup-*')
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertTrue(any('current: 10000' in line for line in self.output))

    def test_unchanged_config_is_not_rewritten_or_backed_up(self):
        original = self.save_current(self.example)
        with patch('dss_configure.setup_config.save_config') as save:
            configure(self.root, self.ask(), self.output.append)
        save.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)

    def test_declining_leaves_original_bytes_unchanged(self):
        original = self.save_current({'data_dir': '/custom/dss', 'port': 10000})
        configure(self.root, self.ask(save='no'), self.output.append)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.root.glob('config.json.backup-*')))

    def test_interrupt_leaves_original_unchanged(self):
        original = self.save_current({'data_dir': '/custom/dss'})
        def cancel(prompt):
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            configure(self.root, cancel, self.output.append)
        self.assertEqual(self.path.read_bytes(), original)

    def test_bad_json_is_never_overwritten(self):
        self.path.write_text('{broken')
        with self.assertRaises(ConfigureError):
            configure(self.root, self.ask(), self.output.append)
        self.assertEqual(self.path.read_text(), '{broken')

    def test_cross_field_validation_failure_does_not_save(self):
        original = self.save_current(self.example)
        configure(self.root, self.ask({'port': '70000'}), self.output.append)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertTrue(any('validation failed' in line for line in self.output))
        self.assertFalse(list(self.root.glob('config.json.backup-*')))

    def test_invalid_numeric_input_reprompts(self):
        attempts = iter(['bad', '10000'])
        default = self.ask()
        def ask(prompt):
            return next(attempts) if prompt.startswith('port [') else default(prompt)
        configure(self.root, ask, self.output.append)
        self.assertEqual(json.loads(self.path.read_text())['port'], 10000)

    def test_concurrent_change_prevents_replacement(self):
        original = self.save_current(self.example)
        self.path.write_text('concurrent change')
        with self.assertRaisesRegex(ConfigureError, 'changed during'):
            save_config(self.path, self.example, original)
        self.assertEqual(self.path.read_text(), 'concurrent change')
        self.assertFalse(list(self.root.glob('config.json.backup-*')))

    def test_symlink_config_is_rejected(self):
        target = self.root / 'target'
        target.write_text(json.dumps(self.example))
        self.path.symlink_to(target)
        with self.assertRaisesRegex(ConfigureError, 'symlink'):
            configure(self.root, self.ask(), self.output.append)
        self.assertEqual(json.loads(target.read_text()), self.example)

    def test_failure_to_replace_retains_original_and_cleans_temporary(self):
        original = self.save_current(self.example)
        changed = deepcopy(self.example)
        changed['port'] = 10000
        with patch('dss_configure.setup_config.os.replace', side_effect=OSError('simulated failure')):
            with self.assertRaises(OSError):
                save_config(self.path, changed, original)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual({p.name for p in self.root.iterdir() if not p.name.startswith('config.json.backup-')},
                         {'config.json', 'examples'})
