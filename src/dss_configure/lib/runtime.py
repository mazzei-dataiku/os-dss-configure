"""Private runtime storage and nondestructive migration of legacy artifacts."""
import fcntl
import os
from pathlib import Path
import stat
import sys
import uuid

from dss_configure.lib.config import ConfigureError


def private_directory(path):
    path = Path(path)
    if path.is_symlink():
        raise ConfigureError('Refusing a symlinked runtime directory.')
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise ConfigureError('Runtime directories must be owned by the account running the toolkit.')
    path.chmod(0o700)
    return path


def prepare_runtime(project):
    project = Path(project).resolve()
    if os.geteuid() == 0 and project.stat().st_uid != 0:
        raise ConfigureError('Run configuration/API commands as the toolkit owner; use root only for --setup-mus-os or --setup-cgroups-os.')
    base = private_directory(project / 'runtime')
    cache = private_directory(base / 'cache')
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(str(base / '.layout.lock'), flags, 0o600)
    archived = []
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_uid != os.getuid():
            raise ConfigureError('Runtime layout lock must be an owned regular file.')
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        candidates = [(project / 'logs', base, 'legacy-logs')]
        candidates += [(project / relative, cache, 'legacy-' + label) for relative, label in (
            ('__pycache__', 'root'), ('lib/__pycache__', 'lib'), ('tasks/__pycache__', 'tasks'), ('os/__pycache__', 'os'))]
        for source, destination, label in candidates:
            if source.is_symlink() or any(parent.is_symlink() for parent in source.parents if parent != project and project in parent.parents):
                raise ConfigureError('Legacy logs/cache use a symlinked path; left untouched. Review before retrying.')
            if not source.exists():
                continue
            info = source.stat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise ConfigureError('Legacy logs/cache must be owned directories not writable by others; left untouched.')
            target = destination / label
            if target.exists() or target.is_symlink():
                target = destination / (label + '-' + uuid.uuid4().hex)
            os.rename(str(source), str(target))
            archived.append(str(target))
        for name in ('lib', 'tasks', 'os'):
            old = project / name
            if old.is_dir() and not old.is_symlink():
                try:
                    old.rmdir()  # Only removes empty old implementation directories.
                except OSError:
                    pass
    finally:
        os.close(fd)
    return base, cache, archived


def activate_cache(project):
    base, cache, archived = prepare_runtime(project)
    if not sys.flags.dont_write_bytecode and not os.environ.get('PYTHONDONTWRITEBYTECODE'):
        sys.pycache_prefix = str(cache)
        sys.dont_write_bytecode = False
        os.environ['PYTHONPYCACHEPREFIX'] = str(cache)
    return archived
