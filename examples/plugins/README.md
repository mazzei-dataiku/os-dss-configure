# Plugin Installation List

Use this guide to ensure a list of DSS plugins, and their required code environments, are installed.

## Prepare Files

```bash
python3 dss_configure.py --enable plugins
```

This copies the missing install-list template into `definitions/plugins/` and preserves existing local files.

Manual equivalent:

```bash
mkdir -p definitions/plugins
cp -n examples/plugins/example-install-list.json definitions/plugins/install_list.json
```

## Edit

Edit the local plugin list:

```bash
vi definitions/plugins/install_list.json
```

The file is a JSON array of plugin IDs. Use DSS plugin IDs, not display names.

## Apply

Install missing plugins as the DSS Linux account:

```bash
python3 dss_configure.py --install-plugins
```

## Behavior

- Already installed plugins are skipped.
- Missing plugins are installed through the DSS API.
- Plugin code environments are created when the plugin metadata requires them.
- If any plugin or code environment fails, the command exits nonzero and logs per-plugin diagnostics.
- Local definition files are Git-ignored and should not be committed.

## Related Files

- Template: `examples/plugins/example-install-list.json`
- Local definitions: `definitions/plugins/`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
