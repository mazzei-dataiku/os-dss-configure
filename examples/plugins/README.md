# Install plugins from a list

To prepare missing local definitions and display edit/run instructions automatically:

```bash
python3 dss_configure.py --enable plugins
```

Existing files are preserved. This only prepares templates; it does not apply DSS settings. The manual copy steps below remain available.

Example: `examples/plugins/example-install-list.json`. Your list: `definitions/plugins/install_list.json` (Git-ignored).

From the toolkit root, as the DSS Linux account, with DSS running:

```bash
mkdir -p definitions/plugins
cp -n examples/plugins/example-install-list.json definitions/plugins/install_list.json
# Edit definitions/plugins/install_list.json, then run:
python3 dss_configure.py --install-plugins
```

Use plugin IDs in one JSON array:

```json
[
  "agent-hub",
  "eks-clusters"
]
```

The command installs missing plugins from the store and creates/assigns a managed code environment when required and not already assigned. The plugin chooses its default interpreter; its Conda setting is respected. Existing plugins are not upgraded, and existing code-environment assignments are not rebuilt or replaced. Presets, credentials, permissions, and other plugin configuration remain unchanged. Linking a newly created environment is the only necessary settings change, and is backed up before saving.

Duplicates are processed once; an empty list is a no-op. Errors on one item do not roll back successful items or prevent independent later items from being checked. The final result lists per-plugin statuses and returns nonzero if any item fails. Review the run log and Plugins GUI; uncertain failures can leave a plugin installed or an environment created but unassigned. Do not blindly rerun an uncertain operation without inspecting DSS first.

Builds can take several minutes. Required interpreters/Conda and network access to the plugin store/package repositories must already be available. No automatic system dependency installation, plugin upgrade/uninstall, preset setup, or environment repair is performed. Existing configured environments are preserved without a health check. See the [main README](../../README.md) for failure handling, backups, task logging, and API-key cleanup.
