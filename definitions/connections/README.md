# Connection definitions

Examples: `examples/connections/`. Your files: `definitions/connections/local/` (Git-ignored).

From the toolkit root, as the DSS Linux account:

```bash
mkdir -p definitions/connections/local
cp examples/connections/example-snowflake.json definitions/connections/local/my-snowflake.json
# Edit your local JSON: connection name, account, database, role, user, etc.
python3 dss_configure.py --add-connection local/my-snowflake
```

Replace `my-snowflake` with your filename; use letters, numbers, hyphens, underscores, or periods. The filename selects the JSON. Its `name` field is the actual DSS connection name and must not already exist. A `.json` suffix on the selector is optional.

For an interactive password prompt, encryption, and saving into the local JSON:

```bash
python3 dss_configure.py --add-connection local/my-snowflake --pass
```

Or pass the name of an exported password variable with `--get-pass VARIABLE_NAME`. Without either option the file is used as supplied. Existing connections are not modified or deleted. Local files are ignored by Git and survive pulls; do not put customer credentials into tracked examples. Existing `definitions/connections/local/` files continue to work. See the [main README](../../README.md) for password handling, supported fields, and API behavior.
