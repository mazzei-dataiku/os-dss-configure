"""Emulated cgroup filesystem: no kernel files, chown, or services are touched."""
from tests import ROOT
import errno
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from dss_configure.host.cgroups import CgroupFS, prepare
from dss_configure.lib.config import ConfigureError


class EmulatedFS(CgroupFS):
    def __init__(self):
        self.owners = {}
        self.writes = []
        self.delegations = []
        self.write_error = None
        self.ignore_write = False

    def populate(self, path):
        path.mkdir(exist_ok=True)
        for name, value in {'cgroup.controllers': 'cpu memory io', 'cgroup.subtree_control': '',
                            'cgroup.procs': '', 'cgroup.threads': '', 'cgroup.events': 'populated 0\nfrozen 0\n',
                            'cgroup.type': 'domain', 'memory.max': 'max'}.items():
            (path / name).write_text(value)

    def mkdir(self, path):
        self.check(path)
        self.populate(path)

    def info(self, path):
        self.check(path)
        info = path.stat()
        uid, gid = self.owners.get(path, (0, 0))
        return SimpleNamespace(st_mode=info.st_mode, st_uid=uid, st_gid=gid)

    def write_controllers(self, path, controllers):
        self.writes.append((path, controllers))
        if self.write_error:
            raise self.write_error
        if not self.ignore_write:
            path.write_text(' '.join(sorted(set(path.read_text().split()) | controllers)))

    def delegate(self, path, owner):
        self.delegations.append(path)
        self.owners[path] = (owner.pw_uid, owner.pw_gid)


class CgroupHostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'cgroup'
        self.fs = EmulatedFS()
        self.fs.populate(self.root)
        self.owner = SimpleNamespace(pw_uid=10000, pw_gid=10000)
        self.mountinfo = '1 0 0:1 / ' + str(self.root) + ' rw - cgroup2 cgroup rw\n'

    def run_prepare(self, root=None):
        return prepare(root or self.root, 'DSS', self.owner, self.mountinfo, self.fs)

    def test_creates_hierarchy_enables_controllers_and_delegates_narrowly(self):
        (self.root / 'cgroup.subtree_control').write_text('io')
        result = self.run_prepare()
        self.assertTrue(result['changed'])
        self.assertEqual(set((self.root / 'cgroup.subtree_control').read_text().split()), {'io', 'cpu', 'memory'})
        self.assertEqual(set((self.root / 'DSS/cgroup.subtree_control').read_text().split()), {'cpu', 'memory'})
        self.assertEqual(len(self.fs.delegations), 4)
        self.assertTrue(all(path == self.root / 'DSS' or path.parent == self.root / 'DSS' for path in self.fs.delegations))
        self.assertNotIn(self.root / 'cgroup.procs', self.fs.delegations)
        self.assertEqual((self.root / 'DSS/memory.max').read_text(), 'max')

    def test_repeat_is_idempotent_preserves_limits_and_custom_child(self):
        self.run_prepare()
        (self.root / 'DSS/memory.max').write_text('123456')
        child = self.root / 'DSS/custom'
        self.fs.populate(child)
        writes = len(self.fs.writes)
        result = self.run_prepare()
        self.assertFalse(result['changed'])
        self.assertEqual(len(self.fs.writes), writes)
        self.assertTrue(child.is_dir())
        self.assertEqual((self.root / 'DSS/memory.max').read_text(), '123456')

    def test_wrong_owner_fails_before_changing_controllers(self):
        self.fs.populate(self.root / 'DSS')
        self.fs.owners[self.root / 'DSS'] = (20000, 20000)
        with self.assertRaisesRegex(ConfigureError, 'conflicting ownership'):
            self.run_prepare()
        self.assertFalse(self.fs.writes)
        self.assertFalse(self.fs.delegations)

    def test_populated_descendants_fail_without_moving_processes(self):
        self.fs.populate(self.root / 'DSS')
        (self.root / 'DSS/cgroup.events').write_text('populated 1\n')
        with self.assertRaisesRegex(ConfigureError, 'contains processes'):
            self.run_prepare()
        self.assertFalse(self.fs.writes)
        self.assertEqual((self.root / 'DSS/cgroup.procs').read_text(), '')

    def test_threaded_hierarchy_is_not_reconfigured(self):
        self.fs.populate(self.root / 'DSS')
        (self.root / 'DSS/cgroup.type').write_text('threaded')
        with self.assertRaisesRegex(ConfigureError, 'domain hierarchy'):
            self.run_prepare()
        self.assertFalse(self.fs.writes)

    def test_unavailable_controllers_fail(self):
        (self.root / 'cgroup.controllers').write_text('memory')
        with self.assertRaisesRegex(ConfigureError, 'unavailable'):
            self.run_prepare()
        self.assertFalse((self.root / 'DSS').exists())

    def test_v1_or_non_cgroup_mount_fails(self):
        self.mountinfo = self.mountinfo.replace('cgroup2', 'tmpfs')
        with self.assertRaisesRegex(ConfigureError, 'cgroup2 mount'):
            self.run_prepare()
        self.assertFalse(self.fs.writes)

    def test_symlink_target_fails(self):
        target = self.root / 'other'
        self.fs.populate(target)
        (self.root / 'DSS').symlink_to(target)
        with self.assertRaisesRegex(ConfigureError, 'symlinked'):
            self.run_prepare()
        self.assertFalse(self.fs.writes)

    def test_busy_nested_ancestor_is_not_changed(self):
        nested = self.root / 'nested'
        self.fs.populate(nested)
        (nested / 'cgroup.procs').write_text('123\n')
        with self.assertRaisesRegex(ConfigureError, 'ancestor contains processes'):
            self.run_prepare(nested)
        self.assertFalse(self.fs.writes)

    def test_all_nested_ancestor_controllers_are_enabled(self):
        nested = self.root / 'nested'
        self.fs.populate(nested)
        self.run_prepare(nested)
        self.assertEqual({path.parent for path, _ in self.fs.writes}, {self.root, nested, nested / 'DSS'})

    def test_kernel_write_failure_reports_partial_state_without_chown(self):
        self.fs.write_error = OSError(errno.EBUSY, 'busy')
        with self.assertRaisesRegex(ConfigureError, 'OS errno 16'):
            self.run_prepare()
        self.assertFalse(self.fs.delegations)

    def test_controller_readback_failure_does_not_report_success(self):
        self.fs.ignore_write = True
        with self.assertRaisesRegex(ConfigureError, 'read-back failed'):
            self.run_prepare()
        self.assertFalse(self.fs.delegations)
