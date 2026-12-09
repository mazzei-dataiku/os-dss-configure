# DSS Configure

A small Python CLI for local DSS administration. Runs as the Linux owner of the DSS data directory, uses DSS-provided Python/libraries, and creates one temporary admin API key per invocation. No key is cached or written to configuration files.

## Configure

Edit the local `config.json` (ignored by Git). `config.example.json` is the tracked template. On another machine, copy the template to `config.json` first.

| Setting | Meaning |
|---|---|
| `data_dir` | Absolute DSS data-directory path. |
| `host`, `port`, `scheme` | Local endpoint. Defaults: `localhost`, `11000`, `http`. HTTPS is supported with certificate verification enabled; the certificate must cover the configured hostname. |
| `command_timeout` | Timeout in seconds for local discovery and dsscli operations. |

The script automatically discovers the active installation and uses `${data_dir}/bin/python`. No installation path or Python path configuration is needed for the normal setup. Advanced overrides (`install_dir`, `python`, `ca_bundle`, and `python_paths`) remain supported if needed; TLS certificate verification stays enabled.

The Python path begins with `${data_dir}/lib/python` and `${install_dir}/python`. For the example layout this gives `/data/dataiku/dss_data/lib/python:/opt/dataiku-dss-15.3.0/python`. Spark/project paths are not required for these tasks. Only `dataikuapi` is imported; the internal `dataiku` package is not needed to construct the public client.

## Test connection to DSS

Run from this toolkit directory as the DSS service account:

```bash
/data/dataiku/dss_data/bin/python dss_configure.py --test
```

Alternatively, run `python3 dss_configure.py --test`; bootstrap re-launches with the configured DSS interpreter if needed. The script always reads `config.json` beside `dss_configure.py`. No additional Python packages are installed.

`--test` creates a temporary key, constructs `dataikuapi.DSSClient`, calls `client.get_instance_info().raw`, closes the HTTP session, and deletes the key. It prints the instance information as JSON only after successful cleanup. It does not change connections. Creating/deleting the key does change DSS authentication state.

## Add a connection from JSON

```bash
python3 dss_configure.py --add-connection dss-configure-demo-snowflake
```

This loads `definitions/connections/dss-configure-demo-snowflake.json`. The filename selects the definition; its `name` field is the actual connection name in DSS. A `.json` suffix is optional. The sample converts the Ansible Snowflake body in the read-only `DSS Configuration/ansible-scripts/connections/example.yml` reference, with a new demo name.

The demo retains the original Snowflake host, database, warehouse, role, schema, and user as example settings; adjust them to your account. Its password starts empty.

### Optional password prompt

```bash
python3 dss_configure.py --add-connection dss-configure-demo-snowflake --pass
```

After checking API access and confirming that the connection does not exist, `--pass` asks for a hidden password, invokes `${data_dir}/bin/dku encrypt-password`, atomically saves the returned encrypted value into `params.password` in the selected JSON file with `0600` permissions, and creates the connection. Neither plaintext nor ciphertext is printed or logged. Encryption output and command arguments are captured without logging; like the native `dku` command, the plaintext is briefly passed as a process argument to that local utility.

Without `--pass`, JSON parameter values are passed as supplied. Empty or absent passwords remain empty or absent; plaintext and already encrypted passwords are accepted without prompting, encrypting, or rewriting the file. The tool no longer expands environment-variable references. An empty-password demo creates configuration only; supply usable credentials later in DSS if needed.

For private instance-specific files that will not conflict with future pulls, copy the demo under the ignored local directory before prompting:

```bash
mkdir -p definitions/connections/local
cp definitions/connections/dss-configure-demo-snowflake.json definitions/connections/local/demo-snowflake.json
python3 dss_configure.py --add-connection local/demo-snowflake --pass
```

`--pass` writes to whichever definition you select, including a tracked demo if selected directly. Keep actual credentials out of commits. An existing connection is rejected before prompting or changing the file. Encryption or save failure prevents creation; if API creation later fails, the encrypted JSON remains available for inspection and reuse. Only `params.password` is handled by these password options.

### Receive a password from an exported variable

```bash
read -rsp 'Snowflake password: ' DSS_DEMO_SNOWFLAKE_PASSWORD; echo
export DSS_DEMO_SNOWFLAKE_PASSWORD
python3 dss_configure.py --add-connection local/demo-snowflake --get-pass DSS_DEMO_SNOWFLAKE_PASSWORD
unset DSS_DEMO_SNOWFLAKE_PASSWORD
```

`--get-pass` takes the variable **name**, without `$`. Do not pass `"$DSS_DEMO_SNOWFLAKE_PASSWORD"`, which would expand the actual password into the command line. The exported variable can also be populated by an external provisioning script or secret manager. The tool does not prompt in this mode; a missing or empty variable stops creation and leaves the JSON unchanged. The encrypted value is saved into the selected JSON just as with `--pass`.

| Mode | Password source | JSON behavior |
|---|---|---|
| No password option | Existing JSON value, including empty or absent | File unchanged |
| `--pass` | Hidden interactive prompt | Save local DSS-encrypted password |
| `--get-pass VARIABLE_NAME` | Exported environment variable; no prompt | Save local DSS-encrypted password |

The two password options are mutually exclusive and require `--add-connection`. Existing connections are never modified or deleted. Variable names may appear in run logs; password values and encryption output do not.

The task lists current connections to verify API access and check the name, calls `client.create_connection(...)` once if absent, and reads back its type. An existing name is an error: no modification or deletion is performed. Permission/network errors are not interpreted as a missing connection. Creation is not automatically retried, and uncertain creation/read-back errors require inspecting DSS first. Successful creation does not test connectivity to Snowflake.

### Reusing an existing connection entry

Copy a single entry from an exported connection definition or `connections.json` into a separate JSON file. Supply `name`, `type`, and `params`; optional create fields are `usableBy`, `allowedGroups`, and `description`. Do not pass the entire name-to-definition mapping. `creationTag` is ignored as generated metadata. Other top-level settings are rejected rather than silently discarded: the public SDK creation method does not accept them, and this initial task intentionally performs no follow-up modifications. Preserve security restrictions; do not strip unsupported restrictions merely to make an export load.

Encrypted passwords are specific to the DSS instance that encrypted them. For another instance, use `--pass` there to replace the password with a locally encrypted value; do not assume ciphertext from another node is portable. Put private instance-specific definitions under `definitions/connections/local/` (Git-ignored), then select them with `--add-connection local/my-connection`. Never commit credentials or a complete private `connections.json` file. JSON bodies and credential values are not logged; successful output contains only the connection name, type, and status.

## Run logs

No arguments displays help and exits successfully. `-h`/`--help` also displays help. Neither creates logs, loads configuration, or connects to DSS. Invalid arguments are rejected before logging starts.

Each task invocation creates a private JSON-lines file in `logs/`, named with a UTC timestamp and a unique ID. The CLI prints its path to stderr once per run, including when switching to the DSS Python interpreter. `logs/` is Git-ignored; the directory uses `0700` and files use `0600`.

Logs record the command arguments, working directory, runtime discovery, API endpoint, execution steps, redacted results, and exit status. Bootstrap relaunches append to the same log. Failures include exception type and source-file/function/line locations, without exception bodies, source lines, local variables, or credential responses. Recognized secret fields and Dataiku API-key strings are redacted from persisted results. Instance metadata can still be sensitive: keep logs private and remove them when no longer needed. No automatic log deletion is performed.

For a failed `--test`, share the failing step, error type, and frame locations from that run's log. Raw API exception messages are intentionally not written because they may contain secrets. A terminal `SIGKILL` or host failure can prevent the final exit record and key cleanup.

## Authentication and failures

Uses the local `bin/dsscli api-key-create --output json --no-header --label "Command Line Configure" --admin true --description "API Admin key to configure Dataiku from command line"`. It captures stdout/stderr without exposing credential responses, accepts the one-element JSON array, and attempts `api-key-delete <id>` in `finally`, including on API failure or Ctrl-C.

Deletion failures produce a nonzero exit status and the key ID for manual revocation. A process killed forcibly, an unparseable response, or a timeout/lost creation response can leave a key behind. No creation or write is automatically retried. Inspect keys labeled `Command Line Configure` before retrying an uncertain operation. Configuration files must never contain an API key.

## Layout

- `dss_configure.py`: argument handling and task lifecycle.
- `bootstrap.py`: DSS discovery, interpreter selection, and import paths.
- `lib/config.py`, `lib/auth.py`, `lib/client.py`: shared configuration, credentials, and client helpers.
- `lib/passwords.py`: hidden prompt, local DSS encryption, and atomic JSON persistence.
- `tasks/connections.py`: create-only connection task.
- `definitions/connections/`: connection JSON definitions; private `local/` files are ignored by Git.
- `tests/`: offline tests with fake CLI/SDK; no live DSS calls.

## Offline verification

```bash
python3 -B -m unittest discover -s tests -v
```

Live Linux/DSS verification is still required for interpreter-wrapper behavior, bundled SDK compatibility, TLS/dsscli configuration. No live instance was changed during initial development.

API references: [DSS client](https://developer.dataiku.com/latest/api-reference/python/client.html), [connection creation](https://developer.dataiku.com/latest/concepts-and-examples/connections.html).

Password encryption reference: [Dataiku password security](https://doc.dataiku.com/dss/latest/security/passwords-security.html).
