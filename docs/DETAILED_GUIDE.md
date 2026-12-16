# DSS Configure Detailed Guide

This file preserves the longer operator reference that previously lived in the root README. Start with [`../README.md`](../README.md) for the short overview and links to feature-specific example guides.
For reusable baseline and secret-injection workflows, see [`AUTOMATION.md`](AUTOMATION.md).

A small Python CLI for local DSS administration. Runs as the Linux owner of the DSS data directory, uses DSS-provided Python/libraries, and creates one temporary admin API key for each API invocation. No key is cached or written to configuration files.

## Configure

Run the interactive helper after cloning or pulling updates:

```bash
git pull
python3 dss_configure.py --setup
python3 dss_configure.py --test
```

`dss_configure.py --setup` walks every field in the tracked `examples/config.example.json`, including nested MUS/cgroup settings. Enter keeps your current value; missing fields are marked **NEW** and offer the example suggestion. Type a replacement value to change it. Booleans accept `yes`/`no`, lists use JSON arrays (such as `["dss_users"]`), and `null` leaves optional values unset. The memory budget must be chosen before cgroups API configuration.

The helper creates `config.json` when missing, preserves existing fields outside the template, validates the result, and asks before saving. Invalid JSON is left untouched. Declining or cancelling leaves the original file unchanged. Changed files are saved atomically with `0600` permissions and a private `config.json.backup-<id>` recovery copy. Both config and recovery copies are Git-ignored. Unchanged configurations are not rewritten. It uses standard Python, needs no DSS connection or API key, and reads/writes files at the checkout root regardless of the current directory. Run it as the account that owns your toolkit configuration.

You can also edit the local `config.json` directly. `examples/config.example.json` is the tracked template.

| Setting | Meaning |
|---|---|
| `data_dir` | Absolute DSS data-directory path. |
| `host`, `port`, `scheme` | Local endpoint. Defaults: `localhost`, `11000`, `http`. HTTPS is supported with certificate verification enabled; the certificate must cover the configured hostname. |
| `command_timeout` | Timeout in seconds for local discovery/dsscli operations and each HTTP connect/read during an explicit cluster attach attempt. |

The script automatically discovers the active installation and uses `${data_dir}/bin/python`. No installation path or Python path configuration is needed for the normal setup. Advanced overrides (`install_dir`, `python`, `ca_bundle`, and `python_paths`) remain supported if needed; TLS certificate verification stays enabled.

The Python path begins with `${data_dir}/lib/python` and `${install_dir}/python`. For the example layout this gives `/data/dataiku/dss_data/lib/python:/opt/dataiku-dss-15.3.0/python`. Spark/project paths are not required for these tasks. Only `dataikuapi` is imported; the internal `dataiku` package is not needed to construct the public client.

## Test connection to DSS

Run from this toolkit directory as the DSS service account:

```bash
/data/dataiku/dss_data/bin/python dss_configure.py --test
```

Alternatively, run `python3 dss_configure.py --test`; bootstrap re-launches with the configured DSS interpreter if needed. The script always reads `config.json` beside `dss_configure.py`. No additional Python packages are installed.

`--test` creates a temporary key, constructs `dataikuapi.DSSClient`, calls `client.get_instance_info().raw`, closes the HTTP session, and deletes the key. It prints the instance information as JSON only after successful cleanup. It does not change connections. Creating/deleting the key does change DSS authentication state.

## Prepare a feature's local definitions

Use `--enable FEATURE` to replace the manual mkdir/copy steps:

```bash
git pull
python3 dss_configure.py --enable messaging-channels
# Follow the printed vi/configuration/run instructions.
```

For example, messaging-channel setup creates missing private JSON under `definitions/messaging_channels/` and prints:

```bash
vi definitions/messaging_channels/corporate-smtp.json
python3 dss_configure.py --add-messaging-channel corporate-smtp --pass
```

It also prepares SES and Teams/Slack examples and shows their edit/run commands. Choose the channel(s) you need; no channel is created merely by enabling the feature.

| Feature | Local definitions / next action |
|---|---|
| `connections` | Snowflake example as `definitions/connections/my-snowflake.json`; edit and run `--add-connection`. |
| `messaging-channels` | SMTP, SES, Teams, and Slack JSON; edit and run the selected `--add-messaging-channel`. |
| `clusters` | Existing EKS attachment example as `definitions/clusters/my-eks.json`; edit and run `--add-cluster`. |
| `plugins` | `definitions/plugins/install_list.json`; edit and run `--install-plugins`. |
| `docker` | Seven named base-image examples; choose the `--build-base-image` commands you need. |
| `containers` | Shared settings, image build, and non-GPU/GPU execution definitions; review and run `--configure-containers`. |
| `spark` | Shared settings, image build, and Spark execution definitions; review and run `--configure-spark`. |
| `cgroups` | Optional `definitions/cgroups/cgroups-v2.json` override; prints OS preparation, memory-budget, and API hints. |
| `mus` | Prints config/root/service-account setup instructions; no separate MUS definition JSON is needed. |

For example:

```bash
python3 dss_configure.py --enable containers
python3 dss_configure.py --enable spark
```

The helper can run before `config.json` or DSS is available. It does not bootstrap DSS Python, create an API key, call DSS, or create a run log. It may initialize runtime/cache and archive legacy logs/cache as described below. It copies tracked JSON templates only, with new directories `0700` and new files `0600`; READMEs remain under `examples/`. It prints `Created`/`Kept` paths and the feature README location without displaying configuration contents. Local objects still contain demo IDs/dummy values until edited. Printed commands are instructions, never executed automatically.

Existing files are never overwritten, even if they contain invalid JSON or older values. Where the existing loader supports legacy `local/` files, a matching legacy file is kept and used in the hints instead of creating a flat file that shadows it. Symlinked definition paths and file/directory collisions are refused. New files are published atomically without replacing a concurrently created file. If setup is interrupted or a filesystem error occurs after some copies, rerun it to complete missing copies.

After a pull, rerunning `--enable FEATURE` adds missing examples but does not merge new fields into existing local files. Review tracked example changes manually when updating an existing definition. An enabled feature means local templates are prepared; applying DSS settings is always the separate printed command. The existing manual mkdir/copy workflow remains valid.

## Definition files

All examples and their instructions live under `examples/<object>/`. Your instance-specific JSON lives under `definitions/<object>/`. The **entire `/definitions/` directory is Git-ignored**; no examples or READMEs are tracked there.

```text
examples/                         # Tracked templates and instructions
├── config.example.json
├── connections/
│   ├── README.md
│   └── example-snowflake.json
├── messaging_channels/
│   ├── README.md
│   └── example-smtp.json         # Also SES, Teams, and Slack examples
├── clusters/
│   ├── README.md
│   └── example-eks.json
├── containers/
│   ├── README.md
│   ├── settings.json
│   ├── build-configs/default-image-build.json
│   └── execution-configs/         # k8s-nongpu and k8s-gpu
├── spark/
│   ├── README.md
│   ├── settings.json
│   ├── build-configs/default-image-build.json
│   └── execution-configs/k8s-spark.json
├── docker/
│   ├── README.md
│   └── example-exec-python.json   # Also R/CDN/CDE/API/Spark examples
├── plugins/
│   ├── README.md
│   └── example-install-list.json
├── cgroups/
│   ├── README.md
│   └── example-cgroups-v2.json
└── fleet-manager/                # Optional FM setup-action examples

definitions/                      # Created locally; entirely Git-ignored
├── connections/my-snowflake.json
├── messaging_channels/corporate-smtp.json
├── clusters/my-eks.json
├── docker/exec-base-python.json
├── containers/                    # settings.json, build-configs/, execution-configs/
├── spark/                         # settings.json, build-configs/, execution-configs/
├── docker/exec-base-r.json
├── plugins/install_list.json
└── cgroups/cgroups-v2.json        # Optional override
```

Copy the relevant example once, edit your definition, then select it by filename (without a directory prefix). Future pulls update examples and instructions without modifying your definitions. See [connection instructions](examples/connections/README.md), [cluster instructions](examples/clusters/README.md), [cgroup instructions](examples/cgroups/README.md), [plugin instructions](examples/plugins/README.md), and [Docker instructions](examples/docker/README.md).

**Existing installations:** no user JSON is moved, rewritten, or deleted by this layout change. Older files under `definitions/<object>/local/` still work with existing `local/<name>` selectors. A bare name first checks `definitions/<object>/<name>.json`, then the older `local/` location if no direct file exists. If both exist, the direct file wins; use an explicit `local/<name>` selector to choose the older one. You can keep existing files where they are; moving them is optional. Existing Git-ignored `config.json` and runtime backups/logs are also unaffected.

## Add a connection from JSON

```bash
mkdir -p definitions/connections
cp examples/connections/example-snowflake.json definitions/connections/my-snowflake.json
# Edit your local JSON, then create the connection:
python3 dss_configure.py --add-connection my-snowflake
```

The filename selects the definition; its `name` field is the actual connection name in DSS. A `.json` suffix is optional. The example converts the Ansible Snowflake body in the read-only reference folder, with a demo DSS connection name. Adjust its Snowflake host, database, warehouse, role, schema, and user for your account. Its password starts empty. See [examples/connections/README.md](examples/connections/README.md).

### Optional password prompt

```bash
python3 dss_configure.py --add-connection my-snowflake --pass
```

After confirming that the connection is absent, `--pass` prompts for a hidden password and encrypts it with the local DSS utility. The encrypted password goes into the create request in memory. Neither plaintext nor ciphertext is printed, logged, or written to the definition by this command. The local encryption utility briefly receives plaintext as a process argument.

Without `--pass`, JSON parameter values are passed as supplied. Empty or absent passwords remain empty or absent; plaintext and already encrypted passwords are accepted without prompting, encrypting, or rewriting the file. The tool no longer expands environment-variable references. An empty-password demo creates configuration only; supply usable credentials later in DSS if needed.

An existing name returns `already_exists` with exit code 0 before credential handling. The command handles only `params.password` through these flags. Remove previously cached passwords from local definitions and supply credentials at runtime for future creates.

### Receive a password from an exported variable

```bash
read -rsp 'Snowflake password: ' DSS_DEMO_SNOWFLAKE_PASSWORD; echo
export DSS_DEMO_SNOWFLAKE_PASSWORD
python3 dss_configure.py --add-connection my-snowflake --get-pass DSS_DEMO_SNOWFLAKE_PASSWORD
unset DSS_DEMO_SNOWFLAKE_PASSWORD
```

`--get-pass` takes the variable **name**, without `$`. Do not pass `"$DSS_DEMO_SNOWFLAKE_PASSWORD"`, which would expand the actual password into the command line. The exported variable can also be populated by an external provisioning script or secret manager. The tool does not prompt in this mode; a missing or empty variable stops creation and leaves the JSON unchanged. The encrypted value is passed to DSS in memory.

| Mode | Password source | JSON behavior |
|---|---|---|
| No password option | Existing JSON value, including empty or absent | File unchanged |
| `--pass` | Hidden interactive prompt | Pass DSS-encrypted password in memory |
| `--get-pass VARIABLE_NAME` | Exported environment variable; no prompt | Pass DSS-encrypted password in memory |

The two password options are mutually exclusive. For connections, use them with `--add-connection`. Existing connections are never modified or deleted. Variable names may appear in run logs; password values and encryption output do not.

The task lists current connections to verify API access and check the name, calls `client.create_connection(...)` once if absent, and reads back its type. An existing name is an error: no modification or deletion is performed. Permission/network errors are not interpreted as a missing connection. Creation is not automatically retried, and uncertain creation/read-back errors require inspecting DSS first. Successful creation does not test connectivity to Snowflake.

### Reusing an existing connection entry

Copy a single entry from an exported connection definition or `connections.json` into a separate JSON file. Supply `name`, `type`, and `params`; optional create fields are `usableBy`, `allowedGroups`, and `description`. Do not pass the entire name-to-definition mapping. `creationTag` is ignored as generated metadata. Other top-level settings are rejected rather than silently discarded: the public SDK creation method does not accept them, and this initial task intentionally performs no follow-up modifications. Preserve security restrictions; do not strip unsupported restrictions merely to make an export load.

Encrypted passwords are specific to the DSS instance that encrypted them. For another instance, use `--pass` to encrypt the supplied password for that instance; do not assume ciphertext from another node is portable. Put private instance-specific definitions under `definitions/connections/` (Git-ignored), then select them with `--add-connection my-connection`. Never commit credentials or a complete private `connections.json` file. JSON bodies and credential values are not logged; successful output contains only the connection name, type, and status.

## Configure container and Spark execution

`--configure-containers` loads `definitions/containers/`; `--configure-spark` loads `definitions/spark/`. Each domain has an optional `settings.json` for shared/default settings, `build-configs/` with one named image build object per JSON file, and `execution-configs/` with one named execution object per JSON file.

`--configure-containers` provisions initial settings only when DSS has no image build, execution configuration, or selected default execution configuration. When any is present it returns `already_exists` and skips the entire apply. Make later container changes in the DSS GUI.

`--configure-spark` applies the initial settings when no Spark image build, execution configuration, or selected default execution configuration exists. On reruns, it refreshes only existing Spark driver host properties in DSS and returns `already_exists` when no refresh is needed. Both commands back up the section before saving changes, check for concurrent changes, and verify the saved settings. Image building and workload tests are separate.

The [container examples](examples/containers/README.md) provide `default-image-build` with dummy ECR settings plus `k8s-nongpu` and `k8s-gpu`. The [Spark examples](examples/spark/README.md) provide a separate `default-image-build` and `k8s-spark`. Both use per-user namespaces. The Spark baseline enables managed AWS credentials from any AWS connection (`ANY_MATCH`) in its execution JSON; Azure/GCP modes remain `NONE`. Edit the copied ECR registry and review the optional default selections before running.

The Spark command detects one private IPv4 address and uses it for Spark driver host properties and the `DKU_BACKEND_EXT_HOST` export in `<data_dir>/bin/env-site.sh`. It reads `data_dir` from `config.json`, makes a private backup before changing the existing file, and leaves DSS services running. If the file update fails after the API step, fix the file issue and rerun the command. See the [Spark examples](examples/spark/README.md) for prerequisites.

## Build Docker base images

Named definitions under `definitions/docker/` select a DSS image type, R support, and a distinct output tag. Common defaults live in `config.json`'s `docker` section; `dss_configure.py --setup` offers the new fields after a pull.

```bash
python3 dss_configure.py --setup
mkdir -p definitions/docker
cp -n examples/docker/example-exec-python.json definitions/docker/exec-base-python.json
cp -n examples/docker/example-exec-r.json definitions/docker/exec-base-r.json
python3 dss_configure.py --build-base-image exec-base-python
python3 dss_configure.py --build-base-image exec-base-r
```

Run as the DSS Linux account with Docker access. `source: build` invokes DSS `--mode build` using the stock distribution base from the container registry. `source: cdn` downloads and loads the matching prebuilt Dataiku archive, then invokes DSS `--mode use`. The source can be selected globally or overridden per definition. No-R examples explicitly use build mode; supported CDN archive variants already contain R.

The helper discovers the installed DSS version/ID, validates flags and tags, prevents duplicate definition tags, checks Docker access, and verifies the final image. CDN downloads use HTTPS, atomic cache publication, archive version/architecture checks, and reusable private caching. Before rebuilding, it removes the exact local output tag and matching local ECR aliases by repository path and tag. Other definition targets and CDN inputs are preserved. The cleanup does not delete remote registry images. DSS may authenticate to and push images to registries configured in its selected image builder, including in `--mode build`; the helper does not guarantee local-only builds. These are explicit builds; Docker can reuse cached layers. Failures may leave intermediate engine artifacts, and daemon work can continue after a client timeout.

Docker definitions also support optional `with_cuda`, `cuda_version`, and `with_xgboost_gpu_support` fields, plus an `additional_args` array for Python flags and supported build customizations. These options require the build source and are validated against installed DSS capabilities; they cannot override core behavior or introduce cleanup/push commands. See `examples/docker/example-exec-slim.json` for the extended format. Additional argument values are redacted in logs.

See [Docker definitions and source settings](examples/docker/README.md) for all options, CDN and Spark/API/CDE examples, tag selection, timeouts, and logging behavior. Raw build output is not persisted because it can contain credentials; commands, exit codes, safe diagnostic hints, and verified results are logged. New custom tags still need selecting in DSS image build configurations. No live Docker/DSS builds were run during development.

## Ensure plugins are installed

Keep a single local list in `definitions/plugins/install_list.json`:

```bash
mkdir -p definitions/plugins
cp -n examples/plugins/example-install-list.json definitions/plugins/install_list.json
# Edit the array of plugin IDs, then run as the DSS Linux account:
python3 dss_configure.py --install-plugins
```

```json
[
  "agent-hub",
  "eks-clusters"
]
```

The file must be a JSON array of plugin IDs, not display names, URLs, objects, or plugin settings. Duplicate IDs are processed once in order. An empty list does not connect to DSS or create an API key. The entire definitions directory stays Git-ignored.

For each ID, the command checks the installed list and installs a missing plugin from the Dataiku store, waiting for its asynchronous task and verifying that the plugin appears afterward. Existing plugins—including development plugins—are retained without update/reinstallation. No version upgrade, deletion, or plugin preset/configuration setup is performed.

When a plugin already has `codeEnvName`, the assignment is preserved without rebuilding or checking the health of that environment. Otherwise the command determines whether a managed code environment is declared, using read-only inspection of the local plugin's `code-env/python` or `code-env/R` descriptor, with API metadata as a fallback. If one is required it calls `plugin.create_code_env()`, honoring the declared Conda flag and allowing DSS to select the plugin's default interpreter. It waits for creation, then sets and saves only the code-environment assignment and reads it back. **This necessary environment assignment is the only plugin setting the command changes**; fresh presets, permissions, and unrelated settings are retained. A private settings backup is saved under `${data_dir}/local/dss_configure/backups/` before assignment.

Already installed plugins with a missing environment assignment are handled too. A plugin without a managed environment needs no environment build. Failure to inspect descriptors is reported rather than silently treated as no environment required. A concurrently selected environment is preserved; a newly created unassigned environment is not deleted automatically.

Plugin/env builds can take several minutes and require compatible Python/R interpreters, Conda if specified, and access to the store/package repositories. The command does not install system interpreters or repair existing environments. It uses the SDK's asynchronous wait API; `command_timeout` is not an overall build deadline. Run logs record each stage, task ID when available, and per-plugin results without dumping presets, raw task output, package-repository URLs, or credentials. Known package/interpreter/trust failures get diagnostic hints; inspect the Plugins GUI/task logs for exact details.

Independent list items continue after a failure. The final JSON contains each plugin's installation/env result and a `failed` count; any failure returns nonzero after API-key cleanup. Completed installs remain installed. An uncertain install/build/save or interruption may leave work running or an unassigned code environment; inspect DSS before retrying. No automatic retry, rollback, uninstall, or environment deletion is performed. Repeating a successful run skips installed plugins and assigned environments.

See [plugin examples and instructions](examples/plugins/README.md) and [Dataiku plugin/code-environment API workflow](https://developer.dataiku.com/latest/concepts-and-examples/plugins.html). No live plugin or package installations were performed during development.

## Create messaging channels from JSON

Copy one of the [SMTP, SES, Teams, or Slack examples](examples/messaging_channels/README.md) into `definitions/messaging_channels/`, edit it, then run:

```bash
python3 dss_configure.py --add-messaging-channel corporate-smtp --pass
```

`--pass` prompts for the SMTP password, SES secret access key, or full webhook URL; `--get-pass ENV_VARIABLE` reads an exported variable instead. Both flags use the local DSS encryption utility and atomically save the ciphertext into `channel_configuration.password` (SMTP), `channel_configuration.secretKey` (SES), or `channel_configuration.webhookUrl` (Teams/Slack) with `0600` permissions before creation. The API receives that encrypted value; neither plaintext nor ciphertext is logged. Ciphertext is specific to its DSS instance. Without a flag, JSON values are used as supplied. The command uses a temporary admin key, calls `create_messaging_channel`, and verifies saved noncredential settings. Existing IDs are refused. No modify/delete or test-message operation is performed; creation does not verify delivery. Channel permissions use the API default. Private definitions remain Git-ignored.

## Register an existing EKS cluster from JSON

The EKS plugin must already be installed. `--add-cluster` creates a DSS cluster definition through the Python API and then tries Start/Attach once. It does not install/update the plugin, provision a new AWS cluster, choose a default execution cluster, or configure Spark/container runtimes. Run while DSS is available, as the DSS service account.

Use a private local definition to keep customer settings out of Git and avoid conflicts after pulls:

```bash
mkdir -p definitions/clusters
cp examples/clusters/example-eks.json definitions/clusters/my-eks.json
# Edit the copied JSON for your existing AWS cluster and region.
python3 dss_configure.py --add-cluster my-eks
```

A `.json` suffix is optional. The filename selects the definition; its `name` is the DSS display name. `params.config.clusterId` is the **existing AWS EKS cluster name**, not a DSS identifier. The server-generated DSS identifier is returned in `cluster_id` after creation/read-back. The tracked example uses a demo DSS name, an example region, and a placeholder AWS name; edit them before use.

```json
{
  "name": "dss-configure-demo-eks",
  "type": "pycluster_eks-clusters_attach-eks-cluster",
  "architecture": "KUBERNETES",
  "params": {
    "config": {
      "connectionInfo": {
        "mode": "INLINE",
        "inlinedConfig": {"region": "us-west-2"}
      },
      "clusterId": "your-existing-eks-cluster"
    }
  }
}
```

The top-level fields are limited to `name`, `type`, `architecture`, and `params`. This first implementation supports only the EKS attachment type and explicitly requires `KUBERNETES`. The plugin parameters follow the reference playbook; they remain provider-specific and need validation against your installed plugin version. Existing provider presets may be represented in `params`; the helper checks the AWS cluster name and the region for INLINE definitions, rather than inventing preset fields. When reusing an export, take only these create fields; generated IDs, runtime state, and other metadata are rejected. This task does not prompt for or encrypt AWS credentials. Keep credentials out of tracked definitions and use the intended AWS identity/preset when explicitly attempting attachment.

Before creation, successful plugin/cluster list calls verify API access, confirm the plugin exists, and check the requested DSS name against existing names/IDs. An existing definition is refused, without modification or deletion. Authentication/network failures are not treated as absence. Creation calls `client.create_cluster(...)` once with an explicit Kubernetes architecture. Read-back uses the returned handle and checks that saved settings contain the requested values. After successful read-back, the command tries the guarded Start/Attach operation below, using the returned DSS identifier. The result keeps `status: registered` and includes an `attachment` result (`attached`, `already_running`, or a warning outcome). `start_attach_performed` reports whether a request was attempted; an unexpected uncertain outcome may report null. The JSON body and provider credentials are not dumped.

A timeout or failed/mismatched read-back may leave a created definition. Inspect Administration > Clusters before retrying; no automatic retry or rollback occurs. The standard temporary admin key is deleted on completion/failure. Successful registration alone does not prove attachment or workload readiness. Check `attachment.status`; only a RUNNING status is reported as attached, and a representative workload test remains separate. No live DSS/AWS calls were made during development.

API references: [cluster creation](https://developer.dataiku.com/latest/api-reference/python/client.html#dataikuapi.DSSClient.create_cluster), [managed cluster workflow](https://doc.dataiku.com/dss/latest/containers/managed-k8s-clusters.html).

## Start/Attach outcomes and later retries

`--add-cluster` automatically tries attachment after registration. If you already have a definition or corrected it in the GUI after a warning, use the same local definition name for an explicit retry:

```bash
python3 dss_configure.py --attach-cluster my-eks
```

Substitute your local definition name. Direct DSS cluster IDs are also accepted for compatibility. The explicit retry uses the same guarded logic as automatic attachment after registration. The attach command reads the current settings from DSS, so corrections made under Administration > Clusters are respected. It does not save your local definition JSON.

The command checks that the registered object has the existing-EKS attachment type and Kubernetes architecture. EKS creation types/manual/other provider clusters are refused. A RUNNING cluster returns `already_running` without sending another start request. Only state NONE permits a start request; STARTING, STOPPING, or unrecognized states produce a warning without one. It calls the SDK's `cluster.start()` once, then reads status once. Only RUNNING is reported as `attached`; a STARTING response is `attach_in_progress`, not confirmed success. No automatic retries, polling, stop/detach, deletion, parameter rewrite, default-cluster selection, or workload submission occurs.

Each SDK HTTP connect/read is bounded by `config.json`'s `command_timeout` (default 60 seconds). This is not an overall wall-clock limit or server-side cancellation. A timeout, interrupt, or failed verification can leave a server operation running or completed: inspect its status in DSS before another attempt. The temporary administrative key is still cleaned up when the client completes or fails normally. Repeated explicit attempts are operator decisions, not an automatic retry loop.

Warnings are printed and recorded as `cluster_attach_warning` with the stage, exception type/HTTP status when available, and a diagnostic category/reason. Recognized patterns distinguish missing/expired/invalid AWS credentials, AWS permission failures, EKS cluster lookup failures, Kubernetes authentication, TLS/DNS/network issues, missing local tools, and configuration rejection. Reasons are fixed explanations derived from known patterns; arbitrary provider error text, response bodies, kubeconfigs, headers, URLs, commands, and credentials are not persisted. For unclassified failures, inspect DSS's cluster operation details for the precise provider message. Stack frames still identify the failing code location.

**For `--add-cluster`, attachment warnings do not fail a successful registration:** the command prints/logs the warning and returns zero after key cleanup. In-progress and uncertain attachment outcomes are not reported as attached. Registration/read-back failures or key-cleanup failures still return nonzero. **For the standalone `--attach-cluster` retry, warnings return nonzero** after key cleanup, including in-progress/uncertain results. The registered definition remains available for GUI correction. Check Administration > Clusters, wait for any ongoing operation to finish, correct the settings if needed, then explicitly rerun `--attach-cluster` with the same definition name or DSS ID. No live DSS/AWS attachment was performed during development; validate against a development cluster before customer rollout.

API reference: [DSS cluster start/status methods](https://developer.dataiku.com/latest/api-reference/python/other-administration.html#dataikuapi.dss.admin.DSSCluster).

## MUS and cgroups v2

These tasks change instance security/resource settings. OS helpers run as root using system Python and do not acquire API keys. The main CLI continues to run as the DSS service account and uses temporary keys. No command automatically stops, starts, or restarts DSS.

### Configuration

Keep your current paths, endpoint, and port. Add the following sections from `examples/config.example.json` to the existing, Git-ignored `config.json`; do not replace your instance configuration with the template:

```json
{
  "dss_user": "dataiku",
  "service_name": "dataiku",
  "service_manager": "systemd",
  "mus": {
    "allowed_user_groups": ["dss_users"],
    "auto_create_users": true,
    "user_mapping": "preserve",
    "auto_created_users_prefix": "dssuser_",
    "auto_created_users_group": "dss_users",
    "auto_created_users_home_base": "/data/home",
    "auto_created_users_link_home_dir": "/home",
    "auto_created_users_min_uid": 10000,
    "additional_allowed_file_dirs": ["/sys/fs/cgroup/DSS"]
  },
  "cgroups": {
    "root": "/sys/fs/cgroup",
    "name": "DSS",
    "memory_limit": null
  }
}
```

Set `dss_user` to the non-root Linux owner of `data_dir`. When omitted, the account is discovered from ownership. `service_manager` selects `systemd` (default) or `fleet_manager`. `service_name` is the standalone systemd unit base name, normally `dataiku`; it is ignored by the lifecycle check in Fleet Manager mode. Installation ID, security-file path, and `dss_datadir` are discovered; do not hardcode them. Review all MUS values for your identity model before running setup.

**Choose `cgroups.memory_limit` before API configuration.** For example, `"10g"` is valid syntax, not a universal recommendation. The template intentionally uses `null` to force an explicit decision. The task rejects unlimited/zero/negative values and budgets at or above physical memory, but does not determine how much memory your workloads, DSS JVMs, and OS require. Kernel placement/resource-limit enforcement still needs a representative workload test.

### Maintenance workflow

For standalone DSS (`service_manager: "systemd"`), run from the toolkit directory on the Linux DSS host during a maintenance window:

```bash
git pull
python3 dss_configure.py --setup  # Review settings; preserve your working port (e.g. 10000).
sudo systemctl stop dataiku
sudo python3 dss_configure.py --setup-mus-os
sudo python3 dss_configure.py --setup-cgroups-os
sudo systemctl start dataiku

# Run these two commands as the configured DSS service account, not root.
python3 dss_configure.py --configure-mus
python3 dss_configure.py --configure-cgroups
```

If the DSS account cannot use sudo, use an existing root session or switch with `su -` (requires the root password and permission to switch). First run `git pull` and `python3 dss_configure.py --setup` as the toolkit/DSS account, then run the OS steps as root:

```bash
su -
# In the root shell; substitute your actual toolkit path and service name.
cd /data/dataiku/os-dss-configure
systemctl stop dataiku
python3 dss_configure.py --setup-mus-os
python3 dss_configure.py --setup-cgroups-os
systemctl start dataiku
exit

# Back in the DSS account's shell and toolkit directory:
python3 dss_configure.py --configure-mus
python3 dss_configure.py --configure-cgroups
```

A direct root login can run the same OS commands without `su` or `sudo`. The toolkit does not require passwordless sudo, prompt for privilege-elevation passwords, or alter sudoers. A sudo failure happens before Python starts, so the helper cannot intercept it. If neither sudo nor a root session is available, a system administrator must perform the OS steps. Stop the workflow on any helper error and inspect its log before starting DSS or applying API settings.

Substitute your configured service name in the manual systemctl commands. Both helpers require an installed DSS node and a verified stopped DSS process status; an active configured service blocks setup. MUS does not require the DSS boot configuration or a registered systemd unit. The cgroups boot helper additionally requires the correct instance-specific boot file and an inactive registered service. The helpers reject mismatched data directories/accounts. Helpers never install DSS, start user workloads, or start/restart services. Existing API/connection commands remain unchanged. Help does not create logs.

### Fleet Manager environments

Set `"service_manager": "fleet_manager"` in `config.json`, or select it when running `python3 dss_configure.py --setup` after pulling updates. In this mode MUS setup skips **all systemctl calls** and does not require `/etc/dataiku/<installid>/dataiku-boot.conf`. Do not set `service_name` to `dataiku-fm-agent`: the agent and DSS are different processes, and agent status does not establish whether DSS is stopped. The toolkit never stops, starts, disables, or rewrites `dataiku-fm-agent.service`.

Stopping `dataiku-fm-agent.service` does **not** stop DSS. For direct DSS maintenance, run `${data_dir}/bin/dss stop` as the DSS Linux account and verify its status. For your example paths/account, these commands run from a root session:

```bash
cd /data/dataiku/os-dss-configure
runuser -u dataiku -- /data/dataiku/dss_data/bin/dss stop
runuser -u dataiku -- /data/dataiku/dss_data/bin/dss status
# Proceed only after status confirms DSS is stopped.
python3 dss_configure.py --setup-mus-os
# Proceed only after setup succeeds.
runuser -u dataiku -- /data/dataiku/dss_data/bin/dss start
runuser -u dataiku -- python3 /data/dataiku/os-dss-configure/dss_configure.py --configure-mus
```

Substitute your configured `data_dir`, toolkit path, and DSS account. The helper independently checks DSS status and refuses to install while it is running. Follow any site-specific Fleet Manager maintenance requirements so DSS stays stopped during setup; the toolkit does not control the agent. Do not power off the VM for these host-side commands. See [Fleet Manager instance stopping](https://knowledge.dataiku.com/latest/admin-deploying/instance-management/reference-reprovision-delete-stop-instance.html).


### Cgroups setup on Fleet Manager

With `service_manager` set to `fleet_manager`, `--setup-cgroups-os` prepares the configured cgroups v2 hierarchy directly. No systemctl command is used, no boot configuration is read/written, and no FM agent settings are changed.

1. Pull the toolkit and run `python3 dss_configure.py --setup` as its owner. Keep `service_manager` set to `fleet_manager`, confirm the cgroup root/name, and choose `cgroups.memory_limit` for the later API step.
2. Complete MUS OS setup and `--configure-mus` first. Cgroups v2 requires UIF/MUS for process placement across delegation boundaries.
3. Stop DSS as its Linux account. Run the cgroups OS helper as root while DSS remains stopped.
4. Start DSS as its Linux account, then run `--configure-cgroups` as that account.

Example from your root session, substituting your paths/account as needed:

```bash
cd /data/dataiku/os-dss-configure
runuser -u dataiku -- /data/dataiku/dss_data/bin/dss stop
runuser -u dataiku -- /data/dataiku/dss_data/bin/dss status
# Proceed only when DSS is stopped.
python3 dss_configure.py --setup-cgroups-os
# Proceed only after setup succeeds.
runuser -u dataiku -- /data/dataiku/dss_data/bin/dss start
# Once DSS is ready:
runuser -u dataiku -- python3 dss_configure.py --configure-cgroups
```

The root helper verifies an actual `cgroup2` mount and CPU/memory availability. It adds only missing controllers in `cgroup.subtree_control` along the parent chain, creates the configured hierarchy if absent, and delegates its directory, `cgroup.procs`, `cgroup.threads`, and `cgroup.subtree_control` to the DSS account. It does not recursively chown descendants, reset controller limits, move/kill processes, or remove other controllers. Existing empty hierarchies owned by root/the DSS account can be reused. Symlinks, unsafe permissions, another account's hierarchy, populated hierarchies, and incompatible domain layouts cause an abort. Kernel changes are not transactional; a failure may leave some controllers enabled or a newly created directory. Inspect the failure before retrying; no automatic kernel rollback occurs.

The root helper requires the MUS security file and extends `additional_allowed_file_dirs` with the configured hierarchy, preserving all other policy. The API command requires MUS to be enabled, validates delegation/write access and the explicit memory budget, backs up settings, and preserves existing limits/placements as described below. OS readiness is not proof that a workload will be correctly placed: test a representative isolated workload afterward.

**Startup persistence:** cgroup directories live in the kernel and do not survive a reboot. This helper prepares the current boot; it does not register a hook with Fleet Manager. Arrange for the same root command to run before DSS starts on every relevant startup/reprovisioning path. Fleet Manager's **After DSS install** setup-action stage runs before DSS starts; an optional command adapter is provided in `examples/fleet-manager/cgroups-setup-action.yml`. That adapter uses FM's built-in task runner only; the Python toolkit does not require a local Ansible installation. Register the action in the applicable FM template and ensure this checkout/config is available at its configured path. Do not run it in the After DSS is started stage. If your lifecycle path bypasses the action, rerun the helper explicitly before starting DSS. Validate action execution and ordering after reboot/reprovisioning; no FM template was modified by the toolkit.

Dataiku notes that Cloud Stacks can already manage cgroups. Review existing paths and placements before changing them; the helper can reuse a compatible empty hierarchy and refuses conflicting ownership or occupied hierarchies. You do not have to replace existing FM resource policies with the sample `DSS` hierarchy. References: [Dataiku cgroups and manual preparation](https://doc.dataiku.com/dss/latest/operations/cgroups.html), [FM setup-action stages](https://doc.dataiku.com/dss/latest/installation/cloudstacks-aws/templates-actions.html), [Linux cgroups v2 delegation](https://docs.kernel.org/admin-guide/cgroup-v2.html).


### What MUS setup changes

`--setup-mus-os` runs `${data_dir}/bin/dssadmin install-impersonation <dss_user>` as root to install/refresh the active DSS security module. It creates the configured auto-created-user group if missing; other allowed groups must already exist. When auto-creation is enabled, it ensures the configured home base/link directory exists and is root-owned and not writable by group/others. It does not rewrite existing Linux users, migrate existing homes, or manage LDAP/SSSD.

Before installation it backs up an existing `/etc/dataiku-security/<installid>/security-config.ini`. After installation it merges generated options with the prior file: existing unrelated sections/keys and comments survive; explicitly configured MUS values are applied; allowed groups/directories are extended without removing existing entries. An existing `dss_datadir` for another instance causes an abort. If the installer fails, restoration of the prior security file is attempted. Other installer side effects are not transactional and may need administrator inspection.

The helper adds `dku.uif.autocreate.normalizeAndShorten=24` to `${data_dir}/config/dip.properties` only if absent and automatic account creation is enabled. Existing values are retained. It does not change unrelated install.ini or sudoers policies itself; the native impersonation installer manages its own security module/sudo integration. Verify its prerequisites and effective sudo permissions before running isolated workloads. The auto-create settings follow the supplied MUS reference and require validation with the installed DSS build and customer identity setup.

`--configure-mus` enables DSS impersonation while preserving unrelated settings and existing group mapping rules. Complete the root OS helper first. The API task does not stat/read `/etc/dataiku-security`, which can legitimately be inaccessible to the DSS Linux account; filesystem validation belongs to the root helper. Do not relax security-directory permissions to run the API task. Its successful read-back confirms DSS settings, not that OS impersonation works; validate isolated workloads separately.

#### All-projects user prefix mapping

To configure the UI's **Pattern matching / All projects / `(.*)` / `dssuser_$1`** rule, add the following within your existing `mus` object (keep its other fields):

```json
"user_mapping": "prefix",
"auto_created_users_prefix": "dssuser_"
```

Or run `python3 dss_configure.py --setup` and choose `prefix` for `mus.user_mapping`. Then run as the DSS account, while DSS is running:

```bash
python3 dss_configure.py --configure-mus
```

This uses the general-settings API to put the global pattern rule at rank 1; the Hadoop replacement is blank so it follows the UNIX mapping. An equivalent existing rule is moved to the first position with its extra fields retained. Other user rules remain in their original relative order **behind the catch-all and may be shadowed**, including existing project-specific rules. Existing group rules and unrelated impersonation settings remain. Settings are backed up before saving; repeats return `unchanged`. This command configures the mapping; it does not itself provision Linux accounts or migrate existing users/homes.

`mus.user_mapping` defaults to `preserve`: existing nonempty user rules stay in place; an empty user-rule list gets the prefix rule only if automatic account creation is enabled, otherwise identity mapping. An empty group-rule list gets identity mapping in either mode. The prefix option is explicit because applying one rule to every incoming user changes how existing workloads select UNIX identities.

The Cloud Stacks UI warning also applies to API changes: managed startup/reconfiguration can overwrite the mapping. The toolkit reports this for FM environments. Keep `mus.user_mapping` in your local config and reapply the API command through the managed startup process if required. An optional built-in FM command adapter is in `examples/fleet-manager/mus-mapping-setup-action.yml`, for the **After DSS is started** stage. Edit its toolkit path/DSS account and register it in the appropriate template. This file is not registered automatically, and it does not replace the earlier root MUS preparation. Verify the mapping after an FM-managed restart/reprovisioning. See [Dataiku identity mapping](https://doc.dataiku.com/dss/latest/user-isolation/initial-setup.html) and [FM setup stages](https://doc.dataiku.com/dss/latest/installation/cloudstacks-aws/templates-actions.html).


### What cgroups setup changes

For `service_manager: "systemd"`, `--setup-cgroups-os` supports unified cgroups **v2 only** and verifies CPU/memory controller availability. It updates the exact `/etc/dataiku/<installid>/dataiku-boot.conf`, preserving unrelated settings and extending existing cgroup/controller lists. It sets `DSS_CGROUP_ROOT`, adds the configured hierarchy to `DSS_CGROUPS`, and enables CPU/memory controllers through `DSS_CGROUP_CONTROLLERS`.

If `/etc/dataiku/<installid>/dataiku-boot.conf` is absent, the MUS helper can still run, but this cgroups boot helper stops with an explanatory error. The path belongs to DSS's optional boot-service installation; its absence alone does not establish how your node is managed. Older/custom services may use a different layout. Have an administrator inspect the existing unit before registering the DSS boot service with the active installation's `scripts/install/install-boot.sh`, or configure persistent delegation through the existing service. The toolkit does not invent a boot file or replace a service automatically. See [DSS boot-service setup](https://doc.dataiku.com/dss/latest/installation/custom/initial-install.html).

DSS's native boot service creates/delegates the hierarchy and enables its controllers on the next explicit service start. The helper does not write arbitrary runtime `/sys` directories itself. If MUS is installed, it appends the delegated hierarchy (normally `/sys/fs/cgroup/DSS`) to its allowed directories without changing `[users]`. Without MUS, boot settings can still be prepared independently.

`--configure-cgroups` verifies the delegated hierarchy, controller state, DSS-account write access, and memory budget. It reads `definitions/cgroups/cgroups-v2.json` if present, then the older `definitions/cgroups/local/cgroups-v2.json` if present, otherwise `examples/cgroups/example-cgroups-v2.json`, substituting the configured hierarchy and memory limit while preserving DSS `${user}` expressions. It updates only `cgroupSettings`; existing custom groups, unrelated limits, and other settings remain. Conflicting nonempty process placements, a different active cgroup version, or a different active mount point cause an abort, not an automatic migration. Missing/empty process placements receive defaults. `jobExecutionKernels` is intentionally not assigned by this template; tune Java/Jek memory separately. The configured budget is a local-workload limit, not a cap on all DSS/OS processes or remote executors.

### Backups, logs, and recovery

Changed host files receive private sibling copies named `*.dss-configure-backup-<id>` before atomic replacement; original file ownership and permissions are retained. Symlinked system configuration paths are rejected. Both OS helpers serialize setup for the same installation with a lock. Host changes across multiple files and the native installer are not one transaction: on failure inspect logs/backups before retrying.

Root helper logs are private under `/var/log/dss-configure/<installid>/logs/`; service-account commands keep their existing toolkit `runtime/logs/`. Host logs record commands and exit codes without dumping security-file contents or raw installer output. API changes back up only the affected settings section under `${data_dir}/local/dss_configure/backups/` with `0600` files, compare fresh settings before saving, and read back the result. Matching settings return `unchanged`. Concurrent changes or uncertain save/read-back failures return nonzero; a recovery-copy path is reported. No automatic API rollback occurs.

Development tests simulate files, groups, services, installer resets, and the API. They do not establish compatibility of a real systemd unit, security module, generated accounts, or cgroup enforcement. Verify startup, effective identity mapping, resource placement/limits, and reboot persistence on a development node before customer rollout.

References: [Dataiku MUS/UIF initial setup](https://doc.dataiku.com/dss/latest/user-isolation/initial-setup.html), [cgroups resource control](https://doc.dataiku.com/dss/latest/operations/cgroups.html). The read-only local Ansible and installer folders were consulted; the toolkit has no runtime dependency on them.

## Run logs

No arguments displays help and exits successfully. `-h`/`--help` also displays help. Neither creates logs, loads configuration, or connects to DSS. Invalid arguments are rejected before logging starts.

Each DSS operation invocation creates a private JSON-lines file in `runtime/logs/`, named with a UTC timestamp and a unique ID. The CLI prints its path to stderr once per run, including when switching to the DSS Python interpreter. `runtime/logs/` is Git-ignored; the directory uses `0700` and files use `0600`.

Logs record the command arguments, working directory, runtime discovery, API endpoint, execution steps, redacted results, and exit status. Bootstrap relaunches append to the same log. Failures include exception type and source-file/function/line locations, without exception bodies, source lines, local variables, or credential responses. Recognized secret fields and Dataiku API-key strings are redacted from persisted results. Instance metadata can still be sensitive: keep logs private and remove them when no longer needed. No automatic log deletion is performed.

For a failed `--test`, share the failing step, error type, and frame locations from that run's log. Raw API exception messages are intentionally not written because they may contain secrets. A terminal `SIGKILL` or host failure can prevent the final exit record and key cleanup.

## Authentication and failures

Uses the local `bin/dsscli api-key-create --output json --no-header --label "Command Line Configure" --admin true --description "API Admin key to configure Dataiku from command line"`. It captures stdout/stderr without exposing credential responses, accepts the one-element JSON array, and attempts `api-key-delete <id>` in `finally`, including on API failure or Ctrl-C.

Deletion failures produce a nonzero exit status and the key ID for manual revocation. A process killed forcibly, an unparseable response, or a timeout/lost creation response can leave a key behind. No creation or write is automatically retried. Inspect keys labeled `Command Line Configure` before retrying an uncertain operation. Configuration files must never contain an API key.

## Layout

```text
os-dss-configure/
├── README.md
├── dss_configure.py                 # One main launcher; no pip install needed
├── config.json                      # Local settings; ignored
├── definitions/                     # Local feature JSON; ignored
├── examples/                        # Tracked templates and instructions
├── src/
│   └── dss_configure/
│       ├── __init__.py
│       ├── cli.py                   # Argument handling and task lifecycle
│       ├── paths.py                 # Checkout root discovery
│       ├── bootstrap.py             # DSS Python/library discovery and re-launch
│       ├── setup_config.py          # Configuration wizard implementation
│       ├── lib/                     # Config, API/auth, logging, shared helpers
│       ├── tasks/                   # Feature-specific API operations
│       └── host/                    # Linux/root MUS and cgroups implementation
├── tests/                           # Offline tests with fake CLI/SDK
└── runtime/                         # Generated state; ignored
    ├── logs/                        # Service-account run logs
    ├── cache/                       # Python bytecode, including archived caches
    └── legacy-logs/                 # Previous root logs, if present
```

The launcher loads the bundled package from `src/` directly. All configuration, example, definition, and runtime paths are resolved from the checkout root, not the current working directory. DSS interpreter re-launching returns through that same launcher. Use the root launcher rather than executing implementation modules directly.

## Upgrade from the previous layout

```bash
git pull
python3 dss_configure.py --setup
python3 dss_configure.py --test
```

`config.json`, its existing backups, and every file under `definitions/` keep their paths and contents during the layout migration. The wizard still asks before saving any configuration changes. No definition migration, regeneration, or automatic JSON overwrite is performed.

On the first non-help local/API command, owned legacy root `logs/` is moved intact into `runtime/legacy-logs/`. If that archive already exists, a unique suffix preserves both histories. Old bytecode directories at `__pycache__/`, `lib/__pycache__/`, `tasks/__pycache__/`, and `os/__pycache__/` are archived under `runtime/cache/legacy-*`. Only empty old `lib/`, `tasks/`, and `os/` directories are removed; other untracked files are left in place. A private lock serializes migration. Symlinked or unowned legacy paths are refused rather than followed or deleted. An interruption can leave a partially completed migration; rerun to complete remaining moves without replacing prior archives.

New bytecode stays under `runtime/cache/`. Help and argument errors create no runtime files. `--setup` and `--enable` can create runtime/cache and archive old artifacts but create no run log or DSS key. Root OS commands disable bytecode writes and do not initialize repository runtime storage; their logs remain under `/var/log/dss-configure/<installid>/logs/`.

The previous entry scripts are replaced by:

| Previous command | Main launcher command |
|---|---|
| `python3 setup_config.py` | `python3 dss_configure.py --setup` |
| `python3 os/setup_mus.py` | `python3 dss_configure.py --setup-mus-os` |
| `python3 os/setup_cgroups.py` | `python3 dss_configure.py --setup-cgroups-os` |

Run `--setup` and API commands as the toolkit/DSS account. Run the OS setup commands as root on Linux with DSS stopped, then start DSS explicitly before API configuration. Existing Fleet Manager actions using the old OS script must be updated to call the launcher with `--setup-cgroups-os`; the tracked adapter example has been updated. Pulling this repository does not change registered FM actions automatically.

## Offline verification

```bash
python3 -B -m unittest discover -s tests -v
```

Live Linux/DSS verification is still required for interpreter-wrapper behavior, bundled SDK compatibility, TLS/dsscli configuration. No live instance was changed during initial development.

API references: [DSS client](https://developer.dataiku.com/latest/api-reference/python/client.html), [connection creation](https://developer.dataiku.com/latest/concepts-and-examples/connections.html).

Password encryption reference: [Dataiku password security](https://doc.dataiku.com/dss/latest/security/passwords-security.html).
