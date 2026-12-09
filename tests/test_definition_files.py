"""Flat definitions and compatibility with existing private local/ files."""
import json
from pathlib import Path
import tempfile
import unittest

from lib.config import ConfigureError
from tasks.connections import connection_path
from tasks.clusters import cluster_path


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
