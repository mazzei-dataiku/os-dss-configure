"""Direct cgroups-v2 preparation for FM; never controls services or processes."""
import os
from pathlib import Path
import re
import stat

from dss_configure.lib.config import ConfigureError

CONTROLLERS = {'cpu', 'memory'}


class CgroupFS:
    """Kernel-file boundary, replaced by an emulated cgroup filesystem in tests."""
    def check(self, path):
        path = Path(path)
        if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
            raise ConfigureError('Refusing a symlinked cgroup path: ' + str(path))

    def read(self, path):
        self.check(path)
        return Path(path).read_text()

    def info(self, path):
        self.check(path)
        return Path(path).stat()

    def mkdir(self, path):
        self.check(path)
        Path(path).mkdir(mode=0o755)

    def write_controllers(self, path, controllers):
        self.check(path)
        # cgroup control files are kernel interfaces, not replaceable disk files.
        fd = os.open(str(path), os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0))
        try:
            command = ' '.join('+' + item for item in sorted(controllers))
            payload = command.encode('ascii')
            if os.write(fd, payload) != len(payload):
                raise ConfigureError('Incomplete cgroup controller write; inspect the hierarchy before retrying.')
        finally:
            os.close(fd)

    def delegate(self, path, owner):
        self.check(path)
        info = self.info(path)
        if info.st_uid != owner.pw_uid or info.st_gid != owner.pw_gid:
            os.chown(str(path), owner.pw_uid, owner.pw_gid, follow_symlinks=False)
        mode = stat.S_IMODE(info.st_mode)
        needed = 0o700 if stat.S_ISDIR(info.st_mode) else 0o600
        if mode & needed != needed:
            os.chmod(str(path), mode | needed, follow_symlinks=False)


def mount_root(path, mountinfo):
    """Find the actual cgroup2 mount, including escaped mountpoint names."""
    mounts = []
    for line in mountinfo.splitlines():
        parts = line.split()
        if '-' not in parts:
            continue
        separator = parts.index('-')
        if len(parts) <= separator + 1 or parts[separator + 1] != 'cgroup2':
            continue
        point = Path(re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), parts[4]))
        if point == path or point in path.parents:
            mounts.append(point)
    if not mounts:
        raise ConfigureError('Configured root is not on a cgroup2 mount; no cgroup files changed.')
    return max(mounts, key=lambda item: len(item.parts))


def enable(fs, directory):
    available = set(fs.read(directory / 'cgroup.controllers').split())
    if not CONTROLLERS <= available:
        raise ConfigureError('CPU/memory controllers unavailable at ' + str(directory))
    current = set(fs.read(directory / 'cgroup.subtree_control').split())
    missing = CONTROLLERS - current
    if missing:
        fs.write_controllers(directory / 'cgroup.subtree_control', missing)
        if not CONTROLLERS <= set(fs.read(directory / 'cgroup.subtree_control').split()):
            raise ConfigureError('Cgroup controller read-back failed at ' + str(directory))
    return bool(missing)


def prepare(root, name, owner, mountinfo, fs=None):
    """Add controllers and narrowly delegate one empty hierarchy; keep limits."""
    fs = fs or CgroupFS()
    root = Path(root)
    delegated = root / name
    try:
        fs.check(root)
        mount = mount_root(root, mountinfo)
        # Do not create arbitrary ancestors inside system-managed hierarchies.
        chain = [mount]
        for part in root.relative_to(mount).parts:
            chain.append(chain[-1] / part)
        for directory in chain:
            info = fs.info(directory)
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise ConfigureError('Cgroup ancestors must be root-owned and not writable by others.')
            if directory != mount and fs.read(directory / 'cgroup.procs').strip():
                raise ConfigureError('An ancestor contains processes; refusing to move them or change its controller layout.')
        # Validate an existing hierarchy before altering any controllers.
        try:
            info = fs.info(delegated)
        except FileNotFoundError:
            info = None
        if info:
            if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, owner.pw_uid) or info.st_mode & 0o022:
                raise ConfigureError('Existing cgroup has conflicting ownership or unsafe permissions; left unchanged.')
            if fs.read(delegated / 'cgroup.procs').strip() or re.search(r'^populated\s+1$', fs.read(delegated / 'cgroup.events'), re.M):
                raise ConfigureError('Existing cgroup contains processes; stop its workloads before setup. No processes were moved.')
            if fs.read(delegated / 'cgroup.type').strip() != 'domain':
                raise ConfigureError('Existing cgroup is not a domain hierarchy; no migration performed.')
            for item in ('cgroup.procs', 'cgroup.threads', 'cgroup.subtree_control'):
                file_info = fs.info(delegated / item)
                if file_info.st_uid not in (0, owner.pw_uid) or file_info.st_mode & 0o022:
                    raise ConfigureError('Existing delegation files have conflicting ownership or unsafe permissions.')
        changed = False
        for directory in chain:
            changed = enable(fs, directory) or changed
        if info is None:
            fs.mkdir(delegated)
            changed = True
        changed = enable(fs, delegated) or changed
        for path in [delegated] + [delegated / item for item in ('cgroup.procs', 'cgroup.threads', 'cgroup.subtree_control')]:
            old = fs.info(path)
            if old.st_uid not in (0, owner.pw_uid) or old.st_mode & 0o022:
                raise ConfigureError('Cgroup delegation file has conflicting ownership or unsafe permissions.')
            mode = 0o700 if path == delegated else 0o600
            changed = changed or old.st_uid != owner.pw_uid or old.st_gid != owner.pw_gid or old.st_mode & mode != mode
            fs.delegate(path, owner)
            actual = fs.info(path)
            if actual.st_uid != owner.pw_uid or actual.st_gid != owner.pw_gid or actual.st_mode & mode != mode:
                raise ConfigureError('Cgroup ownership read-back failed; inspect delegation before starting DSS.')
        return {'changed': changed, 'hierarchy': str(delegated)}
    except OSError as error:
        raise ConfigureError('Cgroup preparation failed (OS errno ' + str(error.errno) + '). Controller changes may be partial; inspect the hierarchy before retrying. No processes were moved and existing limits were not reset.') from None
