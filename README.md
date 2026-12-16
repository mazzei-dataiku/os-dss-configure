# DSS Configure

**Author:** Dataiku Technical Account Manager  
**Version:** v1.0.1

DSS Configure is a small Python command-line toolkit for local Dataiku DSS administration. It runs from a checkout, uses the DSS-provided Python runtime, and performs each DSS API operation with a temporary admin API key that is deleted after the command completes.

The tool is intended for operators who need repeatable, JSON-driven setup for DSS connections, messaging channels, container and Spark execution settings, Docker base images, plugins, clusters, MUS, and cgroups.

## What this tool does

- Uses `config.json` for local DSS endpoint and host settings.
- Uses local JSON definition files under `definitions/` for resources that should be created or merged into DSS.
- Bootstraps into `${data_dir}/bin/python` so no package installation is required.
- Creates one temporary DSS admin API key per operation and removes it before exiting.
- Writes private run logs under `runtime/logs/` with recognized secrets redacted.
- Keeps example templates in `examples/` and private operator files out of Git.

## Install and configure

Clone or update this repository on the DSS host, then run the interactive setup helper as the account that owns the DSS toolkit configuration:

```bash
git pull
python3 dss_configure.py --setup
python3 dss_configure.py --test
```

`--setup` creates or updates `config.json` from `examples/config.example.json`. It preserves existing fields outside the template, validates the result, saves atomically with `0600` permissions, and creates a private recovery copy when changes are written.

`--test` bootstraps into the configured DSS Python, creates a temporary admin key, calls `client.get_instance_info().raw`, closes the API session, deletes the key, and prints the instance information as JSON.

For a complete operational reference, see [`docs/DETAILED_GUIDE.md`](docs/DETAILED_GUIDE.md).
For deployment automation patterns, see [`docs/AUTOMATION.md`](docs/AUTOMATION.md).

## Common commands

| Command | Purpose | Details |
|---|---|---|
| `python3 dss_configure.py --setup` | Create or update local `config.json`. | [`examples/config.example.json`](examples/config.example.json) |
| `python3 dss_configure.py --test` | Validate DSS API connectivity. | [`docs/DETAILED_GUIDE.md`](docs/DETAILED_GUIDE.md) |
| `python3 dss_configure.py --enable connections` | Copy connection examples into `definitions/`. | [`examples/connections/README.md`](examples/connections/README.md) |
| `python3 dss_configure.py --add-connection NAME` | Create a DSS connection from JSON. | [`examples/connections/README.md`](examples/connections/README.md) |
| `python3 dss_configure.py --enable messaging-channels` | Copy messaging-channel examples into `definitions/`. | [`examples/messaging_channels/README.md`](examples/messaging_channels/README.md) |
| `python3 dss_configure.py --add-messaging-channel NAME` | Create a DSS messaging channel from JSON. | [`examples/messaging_channels/README.md`](examples/messaging_channels/README.md) |
| `python3 dss_configure.py --configure-containers` | Provision initial container settings. | [`examples/containers/README.md`](examples/containers/README.md) |
| `python3 dss_configure.py --configure-spark` | Provision Spark settings or refresh the driver IP. | [`examples/spark/README.md`](examples/spark/README.md) |
| `python3 dss_configure.py --build-base-image NAME` | Build or load a DSS Docker base image. | [`examples/docker/README.md`](examples/docker/README.md) |
| `python3 dss_configure.py --push-base-images` | Push configured Kubernetes container and Spark base images and wait for completion. | [Docker guide](examples/docker/README.md#push-configured-base-images) |
| `python3 dss_configure.py --install-plugins` | Ensure plugins and required code envs exist. | [`examples/plugins/README.md`](examples/plugins/README.md) |
| `python3 dss_configure.py --add-cluster NAME` | Register and attempt to attach an existing EKS cluster. | [`examples/clusters/README.md`](examples/clusters/README.md) |
| `python3 dss_configure.py --attach-cluster NAME` | Retry Start/Attach for an existing cluster definition. | [`examples/clusters/README.md`](examples/clusters/README.md) |
| `python3 dss_configure.py --setup-mus-os` | Prepare host OS settings for MUS as root. | [`docs/DETAILED_GUIDE.md`](docs/DETAILED_GUIDE.md) |
| `python3 dss_configure.py --configure-mus` | Enable/configure MUS through DSS. | [`docs/DETAILED_GUIDE.md`](docs/DETAILED_GUIDE.md) |
| `python3 dss_configure.py --setup-cgroups-os` | Prepare host OS cgroups settings as root. | [`examples/cgroups/README.md`](examples/cgroups/README.md) |
| `python3 dss_configure.py --configure-cgroups` | Configure DSS cgroups v2 settings. | [`examples/cgroups/README.md`](examples/cgroups/README.md) |

## Example guides

- [Configuration example](examples/config.example.json)
- [Connections](examples/connections/README.md)
- [Messaging channels](examples/messaging_channels/README.md)
- [Container configuration](examples/containers/README.md)
- [Spark configuration](examples/spark/README.md)
- [Docker base images](examples/docker/README.md)
- [Plugin installation](examples/plugins/README.md)
- [Cluster definitions](examples/clusters/README.md)
- [Cgroup definitions](examples/cgroups/README.md)
- [Fleet Manager setup actions](examples/fleet-manager/)

## Repository layout

```text
dss_configure.py        Launcher; adds src/ to PYTHONPATH and runs the CLI.
src/dss_configure/      CLI, bootstrap, API tasks, host setup, and shared helpers.
examples/               Tracked templates and feature-specific README files.
definitions/            Local private definitions created by --enable; Git-ignored.
docs/                   Longer operator documentation and migration notes.
runtime/                Private logs/cache created at runtime; Git-ignored.
tests/                  Offline pytest coverage for validation and task logic.
```

## Security notes

- Run DSS API operations as the Linux account that owns the DSS data directory.
- Do not commit `config.json`, `definitions/`, `runtime/`, logs, or generated backup files.
- Use `--pass` or `--get-pass ENV_VARIABLE` when a connection or messaging channel needs an encrypted secret saved into its local JSON definition.
- Review the run log path printed on stderr when troubleshooting failed operations.
