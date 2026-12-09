"""Check cgroups template selection after centralizing shared examples."""
from tests import ROOT
from pathlib import Path
import tempfile
import unittest

from dss_configure.lib.config import ConfigureError
from dss_configure.tasks.cgroups import definition_path


class CgroupDefinitionSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve()
        self.local = self.project / 'definitions/cgroups/cgroups-v2.json'
        self.local.parent.mkdir(parents=True)

    def test_default_uses_top_level_example_without_creating_local_file(self):
        self.assertEqual(definition_path(self.project), self.project / 'examples/cgroups/example-cgroups-v2.json')
        self.assertFalse(self.local.exists())

    def test_operator_override_selected_without_rewriting_or_parsing_it(self):
        self.local.write_text('operator-owned template')
        self.assertEqual(definition_path(self.project), self.local)
        self.assertEqual(self.local.read_text(), 'operator-owned template')

    def test_legacy_cgroups_override_is_preserved_and_used(self):
        legacy = self.local.parent / 'local/cgroups-v2.json'
        legacy.parent.mkdir()
        legacy.write_text('legacy config')
        self.assertEqual(definition_path(self.project), legacy)
        self.assertEqual(legacy.read_text(), 'legacy config')

    def test_flat_cgroups_override_takes_precedence_without_altering_legacy(self):
        legacy = self.local.parent / 'local/cgroups-v2.json'
        legacy.parent.mkdir()
        legacy.write_text('legacy config')
        self.local.write_text('new config')
        self.assertEqual(definition_path(self.project), self.local)
        self.assertEqual(legacy.read_text(), 'legacy config')

    def test_symlink_cannot_escape_object_directory(self):
        outside = self.project / 'outside.json'
        outside.write_text('{}')
        self.local.symlink_to(outside)
        with self.assertRaises(ConfigureError):
            definition_path(self.project)

    def test_broken_local_symlink_does_not_silently_fall_back(self):
        self.local.symlink_to(self.local.parent / 'missing.json')
        self.assertEqual(definition_path(self.project), self.local.parent / 'missing.json')
