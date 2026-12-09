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

Alternatively, run `python3 dss_configure.py --test`; bootstrap re-launches with the configured DSS interpreter if needed. Use `--config /absolute/path/config.json` for an alternate configuration. No additional Python packages are installed.

`--test` creates a temporary key, constructs `dataikuapi.DSSClient`, calls `client.get_instance_info().raw`, closes the HTTP session, and deletes the key. It prints the instance information as JSON only after successful cleanup. It does not clone or change connections. Creating/deleting the key does change DSS authentication state.

## Clone a connection

```bash
/data/dataiku/dss_data/bin/python dss_configure.py --clone-connection SOURCE_CONNECTION NEW_CONNECTION
```

This explicitly creates a new connection on the same instance. The source must exist; the destination must not exist. The task copies parameters, permissions, and additional connection settings while retaining the new object's identity and creation metadata. Source settings, including encrypted values, stay in memory and are never printed. This clones configuration only: it does not copy datasets/data, test the backing database, or guarantee that external/user-scoped credentials work under the new name.

The SDK requires creation followed by saving additional settings; these are not transactional. If completion fails, the new connection may remain partially configured. The CLI reports that condition without deleting or overwriting anything. Inspect the target before retrying.

## Run logs

No arguments displays help and exits successfully. `-h`/`--help` also displays help. Neither creates logs, loads configuration, or connects to DSS. Invalid arguments are rejected before logging starts.

Each task invocation creates a private JSON-lines file in `logs/`, named with a UTC timestamp and a unique ID. The CLI prints its path to stderr. `logs/` is Git-ignored; the directory uses `0700` and files use `0600`.

Logs record the command arguments, working directory, runtime discovery, API endpoint, execution steps, redacted results, and exit status. Bootstrap relaunches append to the same log. Failures include exception type and source-file/function/line locations, without exception bodies, source lines, local variables, or credential responses. Recognized secret fields and Dataiku API-key strings are redacted from persisted results. Instance metadata can still be sensitive: keep logs private and remove them when no longer needed. No automatic log deletion is performed.

For a failed `--test`, share the failing step, error type, and frame locations from that run's log. Raw API exception messages are intentionally not written because they may contain secrets. A terminal `SIGKILL` or host failure can prevent the final exit record and key cleanup.

## Authentication and failures

Uses the local `bin/dsscli api-key-create --output json --no-header --label "Command Line Configure" --admin true --description "API Admin key to configure Dataiku from command line"`. It captures stdout/stderr without exposing credential responses, accepts the one-element JSON array, and attempts `api-key-delete <id>` in `finally`, including on API failure or Ctrl-C.

Deletion failures produce a nonzero exit status and the key ID for manual revocation. A process killed forcibly, an unparseable response, or a timeout/lost creation response can leave a key behind. No creation or write is automatically retried. Inspect keys labeled `Command Line Configure` before retrying an uncertain operation. Configuration files must never contain an API key.

## Layout

- `dss_configure.py`: argument handling and task lifecycle.
- `bootstrap.py`: DSS discovery, interpreter selection, and import paths.
- `lib/config.py`, `lib/auth.py`, `lib/client.py`: shared configuration, credentials, and client helpers.
- `tasks/connections.py`: explicit connection clone task.
- `tests/`: offline tests with fake CLI/SDK; no live DSS calls.

## Offline verification

```bash
python3 -B -m unittest discover -s tests -v
```

Live Linux/DSS verification is still required for interpreter-wrapper behavior, bundled SDK compatibility, TLS/dsscli configuration, and real connection credentials. No live instance was changed during initial development.

API references: [DSS client](https://developer.dataiku.com/latest/api-reference/python/client.html), [connection settings](https://developer.dataiku.com/latest/api-reference/python/connections.html).
