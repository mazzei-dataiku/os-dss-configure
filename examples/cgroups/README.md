# Cgroup Definitions

Use this guide to configure DSS cgroups v2 settings after host cgroup setup is complete.

## Prepare Files

For normal setup, choose the cgroup hierarchy and memory budget in `config.json`; no local cgroup JSON file is required. `--configure-cgroups` uses `examples/cgroups/example-cgroups-v2.json` as the default placement template.

Create a local override only when you need custom process placements or additional limits:

```bash
python3 dss_configure.py --enable cgroups
```

Manual equivalent:

```bash
mkdir -p definitions/cgroups
cp -n examples/cgroups/example-cgroups-v2.json definitions/cgroups/cgroups-v2.json
```

## Edit

If you created a local override, edit it before applying settings:

```bash
vi definitions/cgroups/cgroups-v2.json
```

Review these placeholders and settings:

| Value | Purpose |
|---|---|
| `__CGROUP_ROOT__` | Replaced from `config.json` cgroup root. |
| `__CGROUP_NAME__` | Replaced from `config.json` cgroup name. |
| `__MEMORY_LIMIT__` | Replaced from `config.json` memory budget. |
| `${user}` | DSS expression preserved for per-user placements. |

## Apply

Run the OS helper as root while DSS is stopped, then start DSS and apply API settings as the DSS Linux account:

```bash
python3 dss_configure.py --setup-cgroups-os
python3 dss_configure.py --configure-cgroups
```

## Behavior

- Cgroups v2 is the supported target.
- MUS must be enabled before cgroups configuration.
- `definitions/cgroups/cgroups-v2.json` overrides the tracked example when present.
- The older `definitions/cgroups/local/cgroups-v2.json` path remains supported when the preferred override is absent.
- Existing conflicting placements cause an abort; custom overrides do not authorize automatic migration.

## Related Files

- Template: `examples/cgroups/example-cgroups-v2.json`
- Local definitions: `definitions/cgroups/`
- Host setup details: `../../docs/DETAILED_GUIDE.md`
