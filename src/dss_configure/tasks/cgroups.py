"""Apply cgroups-v2 resource settings after OS delegation is ready."""
from copy import deepcopy
import json
import os
from pathlib import Path

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.security_config import cgroup_settings, memory_bytes
from dss_configure.lib.settings import update_section, contains


def validate_host(config, meminfo=Path('/proc/meminfo')):
    values = cgroup_settings(config, require_limit=True)
    root = Path(values['root'])
    delegated = root / values['name']
    try:
        if not {'cpu', 'memory'}.issubset((root / 'cgroup.controllers').read_text().split()):
            raise ConfigureError('Required cgroups-v2 controllers are unavailable.')
        for parent in (root, delegated):
            if not {'cpu', 'memory'}.issubset((parent / 'cgroup.subtree_control').read_text().split()):
                raise ConfigureError('Cgroup controllers are not enabled; run OS setup and start DSS first.')
        if not os.access(delegated, os.W_OK | os.X_OK) or not os.access(delegated / 'cgroup.procs', os.W_OK):
            raise ConfigureError('DSS account cannot manage its delegated cgroup directory.')
        total_line = next(line for line in meminfo.read_text().splitlines() if line.startswith('MemTotal:'))
        total_bytes = int(total_line.split()[1]) * 1024
        if memory_bytes(values['memory_limit']) >= total_bytes:
            raise ConfigureError('Cgroup memory budget must be below physical host memory; reserve memory for DSS and the OS.')
    except (OSError, StopIteration, ValueError):
        raise ConfigureError('Cannot verify Linux cgroups delegation or physical memory. Run the OS setup helper and start DSS first.') from None
    return values


def merge_settings(current, desired):
    if current.get('enabled') and current.get('cgroupsVersion') not in (None, 'CGROUPS_V2'):
        raise ConfigureError('Existing enabled cgroups use a different version; no automatic migration performed.')
    for key, value in desired.items():
        if key == 'cgroups':
            groups = current.setdefault('cgroups', [])
            for wanted in value:
                group = next((g for g in groups if g.get('cgroupPathTemplate') == wanted['cgroupPathTemplate']), None)
                if group is None:
                    groups.append(deepcopy(wanted))
                    continue
                limits = group.setdefault('limits', [])
                for limit in wanted['limits']:
                    existing = next((v for v in limits if v.get('key', '').strip() == limit['key']), None)
                    if existing is None:
                        limits.append(deepcopy(limit))
                    else:
                        existing['value'] = limit['value']
        elif isinstance(value, dict) and 'targets' in value:
            target = current.setdefault(key, {})
            existing = target.get('targets', [])
            requested = value['targets']
            if requested and existing and not all(any(contains(actual, item) for actual in existing) for item in requested):
                raise ConfigureError('An existing process placement conflicts with the requested cgroup hierarchy; no settings saved. Review it before changing resource control.')
            if not existing:
                target['targets'] = deepcopy(requested)
        elif key == 'cgroupsV2Controllers':
            current[key] = ','.join(dict.fromkeys([c.strip() for c in current.get(key, '').split(',') if c.strip()] + value.split(',')))
        elif key == 'hierarchiesMountPoint' and current.get('enabled') and current.get(key, value) != value:
            raise ConfigureError('Existing cgroup mount point differs; no settings saved.')
        else:
            current[key] = value
    return current


def definition_path(project):
    """Use an operator's local template when present, otherwise the example."""
    project = Path(project).resolve()
    definitions = project / "definitions"
    for local in (definitions / 'cgroups/cgroups-v2.json', definitions / 'cgroups/local/cgroups-v2.json'):
        if local.exists() or local.is_symlink():
            resolved = local.resolve()
            if (definitions / 'cgroups').resolve() not in resolved.parents:
                raise ConfigureError('Cgroups definition must stay under definitions/cgroups/.')
            return resolved
    return project / 'examples/cgroups/example-cgroups-v2.json'


def configure_cgroups(client, config, definition_path, meminfo=Path('/proc/meminfo')):
    if not client.get_general_settings().get_raw().get('impersonation', {}).get('enabled'):
        raise ConfigureError('Cgroups v2 requires MUS/UIF to be enabled. Complete OS MUS setup and --configure-mus first.')
    values = validate_host(config, meminfo)
    try:
        text = Path(definition_path).read_text().replace('__CGROUP_NAME__', values['name']).replace('__CGROUP_ROOT__', values['root']).replace('__MEMORY_LIMIT__', values['memory_limit'])
        desired = json.loads(text)
    except (OSError, ValueError):
        raise ConfigureError('Cannot load the cgroups-v2 JSON definition.') from None
    return update_section(client, config, 'cgroupSettings', lambda current: merge_settings(current, desired))
