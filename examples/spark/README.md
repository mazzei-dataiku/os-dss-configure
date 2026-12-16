# Spark Configuration

Use this guide to merge DSS Spark image build configurations, execution configurations, and shared Spark settings from local JSON files.

## Prepare Files

```bash
python3 dss_configure.py --enable spark
```

This copies missing files into `definitions/spark/` and preserves existing local files.

Manual equivalent:

```bash
mkdir -p definitions/spark/build-configs definitions/spark/execution-configs
cp -n examples/spark/settings.json definitions/spark/settings.json
cp -n examples/spark/build-configs/*.json definitions/spark/build-configs/
cp -n examples/spark/execution-configs/*.json definitions/spark/execution-configs/
```

## Edit

Edit the copied files before applying them:

```bash
vi definitions/spark/settings.json
vi definitions/spark/build-configs/default-image-build.json
vi definitions/spark/execution-configs/k8s-spark.json
```

Review these areas:

| File | Purpose |
|---|---|
| `settings.json` | Shared Spark settings and default Spark execution-config selections. |
| `build-configs/*.json` | Spark image build settings, registry, builder, and image names. |
| `execution-configs/*.json` | Spark-on-Kubernetes settings, resources, credentials mode, node selectors, and driver host values. |

Replace dummy registry values, namespaces, groups, resource requests, managed cloud credential settings, and optional selectors with values for your DSS environment.

## Apply

Merge all local Spark definitions as the DSS Linux account:

```bash
python3 dss_configure.py --configure-spark
```

## Behavior

- The command validates the local definitions under `definitions/spark/`.
- When DSS has no Spark image build, execution configuration, or selected default execution configuration, it applies the initial definitions.
- If Spark configuration already exists, the command refreshes only existing driver host properties. It reports `already_exists` when no host value needs changing.
- The command does not install Spark, build images, attach clusters, select a default cluster, or launch Spark jobs.

## Driver Host Handling

The command detects one private IPv4 address on the DSS node. It uses that address for the existing \`spark.driver.host\` and \`spark.dku.driver.host\` properties and for \`export DKU_BACKEND_EXT_HOST=...\` in \`<data_dir>/bin/env-site.sh\`. On the first run it reconciles the driver properties supplied in the local definitions. Executor settings are outside this refresh.

The \`data_dir\` comes from \`config.json\`. The command requires an existing, writable \`env-site.sh\`. It replaces a simple assignment or appends the export if missing. Other lines are preserved, and a private backup is made only when the file changes. If the API save succeeds but the file update fails, correct the file issue and rerun the same command. The command leaves DSS services running. Follow your DSS restart procedure separately when the running backend needs to load the new environment.

## Managed Credentials

Spark execution configs may include managed cloud credential settings. Review provider mode, connection selections, and DSS support in the installed version before applying. Secret values and property bodies are not logged.

## Related Files

- Templates: `examples/spark/`
- Local definitions: `definitions/spark/`
- Docker image builds: `../docker/README.md`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
