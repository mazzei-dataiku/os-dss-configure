# Connection Definitions

Use this guide to create DSS connection definitions from local JSON files.

## Prepare Files

```bash
python3 dss_configure.py --enable connections
```

This copies missing templates into `definitions/connections/` and preserves existing local files.

Manual equivalent:

```bash
mkdir -p definitions/connections
cp -n examples/connections/example-snowflake.json definitions/connections/my-snowflake.json
```

## Edit

Edit the local file before running the apply command:

```bash
vi definitions/connections/my-snowflake.json
```

Review these values:

| Field | Purpose |
|---|---|
| `name` | DSS connection name to create. |
| `type` | DSS connection type, such as `Snowflake`. |
| `params` | Connection-specific settings, account, database, role, user, warehouse, and similar values. |
| `usableBy` / `allowedGroups` | DSS access controls for the connection. |
| `description` | Optional DSS description. |

## Apply

Create the connection as the DSS Linux account:

```bash
python3 dss_configure.py --add-connection my-snowflake --pass
```

Use `--pass` to prompt for the connection password, encrypt it with local DSS, save it into the local JSON, and then create the connection. Use `--get-pass ENV_VARIABLE` instead when automation should read the secret from an exported environment variable.

## Behavior

- The command reads `definitions/connections/<name>.json`.
- It creates a new connection through the DSS API.
- It does not update or delete an existing DSS connection with the same name.
- Local definition files are Git-ignored and should not be committed.
- Templates under `examples/` are tracked examples; do not store credentials there.

## Related Files

- Template: `examples/connections/example-snowflake.json`
- Local definitions: `definitions/connections/`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
