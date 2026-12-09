# Connection definitions

To prepare missing local definitions and display edit/run instructions automatically:

```bash
python3 dss_configure.py --enable connections
```

Existing files are preserved. This only prepares templates; it does not apply DSS settings. The manual copy steps below remain available.

Examples: `examples/connections/`. Your files: `definitions/connections/` (Git-ignored).

From the toolkit root, as the DSS Linux account:

```bash
mkdir -p definitions/connections
cp examples/connections/example-snowflake.json definitions/connections/my-snowflake.json
# Edit your local JSON: connection name, account, database, role, user, etc.
python3 dss_configure.py --add-connection my-snowflake
```

Replace `my-snowflake` with your filename; use letters, numbers, hyphens, underscores, or periods. The filename selects the JSON. Its `name` field is the actual DSS connection name and must not already exist. A `.json` suffix on the selector is optional.

For an interactive password prompt, encryption, and saving into the local JSON:

```bash
python3 dss_configure.py --add-connection my-snowflake --pass
```

Or pass the name of an exported password variable with `--get-pass VARIABLE_NAME`. Without either option the file is used as supplied. Existing connections are not modified or deleted. Local files are ignored by Git and survive pulls; do not put customer credentials into tracked examples. Existing files under the old `definitions/connections/local/` folder are preserved and still work with `--add-connection local/<name>`; a bare name also finds them when no direct definition exists. No automatic migration is performed. See the [main README](../../README.md) for password handling, supported fields, and API behavior.
