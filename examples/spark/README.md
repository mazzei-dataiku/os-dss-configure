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

- The command reads every local file under `definitions/spark/`.
- Build and execution configurations merge by `name`.
- Spark `conf` and other keyed lists merge by key.
- Explicit values update matching DSS entries; omitted fields are preserved.
- There is no deletion operation.
- Identical reruns do not save again.
- The command does not install Spark, build images, attach clusters, select a default cluster, or launch Spark jobs.

## Driver Host Handling

Only `spark.driver.host` and `spark.dku.driver.host` entries explicitly present in local execution definitions are reconciled.

- Valid local IPv4 addresses or DNS names resolving to local IPv4 addresses are preserved.
- Empty, loopback, unresolved, nonlocal, or `__LOCAL_PRIVATE_IP__` values are replaced with this host's detected private IPv4 address.
- If the private address is ambiguous or unavailable, the command stops without saving.
- Corrections are saved in DSS through the API and are not written back to local JSON.

## Managed Credentials

Spark execution configs may include managed cloud credential settings. Review provider mode, connection selections, and DSS support in the installed version before applying. Secret values and property bodies are not logged.

## Related Files

- Templates: `examples/spark/`
- Local definitions: `definitions/spark/`
- Docker image builds: `../docker/README.md`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
