"""Flat definitions and compatibility with existing private local/ files."""
from tests import ROOT
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.definitions import read_definition
from dss_configure.tasks.connections import connection_path
from dss_configure.tasks.clusters import cluster_path


class DefinitionFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / 'local').mkdir()

    def test_bare_selector_finds_legacy_file_without_moving_or_rewriting(self):
        legacy = self.root / 'local/demo.json'
        original = '{"private":"unchanged"}\n'
        legacy.write_text(original)
        for resolve in (connection_path, cluster_path):
            with self.subTest(resolve=resolve.__name__):
                self.assertEqual(resolve('demo', self.root), legacy)
                self.assertEqual(resolve('local/demo.json', self.root), legacy)
                self.assertEqual(legacy.read_text(), original)
                self.assertFalse((self.root / 'demo.json').exists())

    def test_direct_definition_has_priority_but_legacy_can_be_selected(self):
        direct = self.root / 'demo.json'
        legacy = self.root / 'local/demo.json'
        direct.write_text('direct settings')
        legacy.write_text('legacy settings')
        for resolve in (connection_path, cluster_path):
            self.assertEqual(resolve('demo.json', self.root), direct)
            self.assertEqual(resolve('local/demo', self.root), legacy)
        self.assertEqual(direct.read_text(), 'direct settings')
        self.assertEqual(legacy.read_text(), 'legacy settings')

    def test_broken_direct_definition_is_not_replaced_by_legacy_fallback(self):
        (self.root / 'demo.json').symlink_to(self.root / 'missing.json')
        (self.root / 'local/demo.json').write_text('legacy settings')
        for resolve in (connection_path, cluster_path):
            self.assertEqual(resolve('demo', self.root), self.root / 'missing.json')

    def test_legacy_symlink_cannot_escape_object_directory(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            external = Path(elsewhere) / 'private.json'
            external.write_text('{}')
            (self.root / 'local/demo.json').symlink_to(external)
            for resolve in (connection_path, cluster_path):
                with self.assertRaises(ConfigureError):
                    resolve('demo', self.root)


class DefinitionReadErrorsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_missing_file_reports_selected_path(self):
        with self.assertRaisesRegex(ConfigureError, 'Definition file not found') as error:
            read_definition('my-eks', self.root)
        self.assertIn(str(self.root / 'my-eks.json'), str(error.exception))

    def test_invalid_json_reports_position_without_values(self):
        (self.root / "my-eks.json").write_text("{" + chr(10) + "secret-value}")
        with self.assertRaisesRegex(ConfigureError, 'line 2, column 1') as error:
            read_definition('my-eks', self.root)
        self.assertNotIn('secret-value', str(error.exception))

    def test_unreadable_file_reports_permission_problem(self):
        (self.root / 'my-eks.json').write_text('{}')
        with patch.object(Path, 'read_text', side_effect=PermissionError(13, 'sensitive exception body')):
            with self.assertRaisesRegex(ConfigureError, 'Permission denied reading') as error:
                read_definition('my-eks', self.root)
        self.assertNotIn('sensitive exception body', str(error.exception))

    def test_invalid_encoding_has_a_specific_error(self):
        (self.root / 'my-eks.json').write_bytes(b'\xff')
        with self.assertRaisesRegex(ConfigureError, 'UTF-8'):
            read_definition('my-eks', self.root)

    def test_legacy_file_errors_name_actual_selected_path(self):
        legacy = self.root / 'local/my-eks.json'
        legacy.parent.mkdir()
        legacy.write_text('not json')
        with self.assertRaises(ConfigureError) as error:
            read_definition('my-eks', self.root)
        self.assertIn(str(legacy), str(error.exception))
