# Cgroup definitions

To prepare missing local definitions and display edit/run instructions automatically:

```bash
python3 dss_configure.py --enable cgroups
```

Existing files are preserved. This only prepares templates; it does not apply DSS settings. The manual copy steps below remain available.

Example/default: `examples/cgroups/example-cgroups-v2.json`. Optional local override: `definitions/cgroups/cgroups-v2.json` (Git-ignored).

For the normal setup, choose your hierarchy and memory budget in `config.json`; no JSON copy is required. `--configure-cgroups` uses the example as its default placement template.

If you need custom process placements or additional limits, copy the example once:

```bash
mkdir -p definitions/cgroups
cp examples/cgroups/example-cgroups-v2.json definitions/cgroups/cgroups-v2.json
# Edit the local template, retaining the placeholders where appropriate.
python3 dss_configure.py --configure-cgroups
```

The local override has a fixed filename: `cgroups-v2.json`. When it exists it is used in preference to the older `definitions/cgroups/local/cgroups-v2.json` and the example; an invalid local file causes an error rather than silently falling back. The older `local/` override remains supported and is left untouched. The example is used only when neither override exists.

`__CGROUP_ROOT__`, `__CGROUP_NAME__`, and `__MEMORY_LIMIT__` are substituted from `config.json`. DSS `${user}` expressions remain intact. Templates support cgroups v2 only. Existing conflicting placements cause an abort; custom overrides do not authorize automatic migration of existing placements.

Run the OS cgroups helper as root while DSS is stopped before applying API settings. Then start DSS and run `--configure-cgroups` as the DSS account. MUS must be enabled and the memory budget configured. These API and OS prerequisites have not changed. See the [main README](../../README.md) for standalone/Fleet Manager setup and startup persistence.
