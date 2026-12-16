# Connection Definitions

Use this guide to create DSS connection definitions from local JSON files.

## Prepare Files

```bash
python3 dss_configure.py --enable connections
```

This copies missing templates into `definitions/connections/` and preserves existing local files.

For another connector, copy the example you need:

```bash
mkdir -p definitions/connections
cp -n examples/connections/postgresql.json definitions/connections/postgresql.json
```

| Example | DSS API type | Authentication and prerequisites |
|---|---|---|
| [snowflake.json](snowflake.json) | `Snowflake` | Password. Replace the account host, database, warehouse, role, schema, and user. |
| [postgresql.json](postgresql.json) | `PostgreSQL` | Password. Replace the host, database, and user. |
| [mysql.json](mysql.json) | `MySQL` | Password. Replace the host, database, and user. |
| [sql-server.json](sql-server.json) | `SQLServer` | SQL Server login. Replace the host, database, and user. |
| [redshift.json](redshift.json) | `Redshift` | Database login. Replace the endpoint, database, and user. |
| [mongodb.json](mongodb.json) | `MongoDB` | URI without credentials. Configure authentication in DSS if required. |
| [s3.json](s3.json) | `EC2` | STS assume role. Replace the role ARN, region, bucket, and prefix. The DSS runtime identity needs permission to assume the role. |
| [azure-blob.json](azure-blob.json) | `Azure` | Shared key. Replace the storage account and container, then configure the storage access key in DSS. |
| [gcs.json](gcs.json) | `GCS` | Service account key. Replace the project, service account, and bucket, then configure the service account key in DSS. |
| [filesystem.json](filesystem.json) | `Filesystem` | Replace the root with a directory accessible to DSS. |

The [Dataiku connection API](https://developer.dataiku.com/latest/concepts-and-examples/connections.html#creating-a-connection) takes a connection name, a type, and connector-specific parameters. Install any required drivers on your DSS instance and review the connection's access controls before creating it. For Azure Blob and GCS, use the DSS UI if your instance requires the key when creating the connection. The JSON examples omit those keys because the CLI credential flags only populate `params.password`.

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

After copying and editing a different password-based example, pass its filename without the extension:

```bash
python3 dss_configure.py --add-connection postgresql --pass
```

Use `--pass` to prompt for the connection password, encrypt it with local DSS, and pass it to DSS in memory. Use `--get-pass ENV_VARIABLE` instead when automation should read the secret from an exported environment variable.

## Behavior

- The command reads `definitions/connections/<name>.json`.
- It creates a new connection through the DSS API when the name is available.
- An existing name returns `already_exists` and exits successfully before credential handling.
- Credential flags leave the definition untouched. Remove any previously cached passwords from local definitions.
- Local definition files are Git-ignored and should not be committed.
- Templates under `examples/` are tracked examples; do not store credentials there.

## Related Files

- Template: `examples/connections/example-snowflake.json`
- Local definitions: `definitions/connections/`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
