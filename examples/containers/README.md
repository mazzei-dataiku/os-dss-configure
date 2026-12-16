# Container Configuration

Use this guide to provision initial DSS container image builds, execution configurations, and shared settings from local JSON files.

## Prepare Files

```bash
python3 dss_configure.py --enable containers
```

This copies missing files into `definitions/containers/` and preserves existing local files.

Manual equivalent:

```bash
mkdir -p definitions/containers/build-configs definitions/containers/execution-configs
cp -n examples/containers/settings.json definitions/containers/settings.json
cp -n examples/containers/build-configs/*.json definitions/containers/build-configs/
cp -n examples/containers/execution-configs/*.json definitions/containers/execution-configs/
```

## Edit

Edit the copied files before applying them:

```bash
vi definitions/containers/settings.json
vi definitions/containers/build-configs/default-image-build.json
vi definitions/containers/execution-configs/k8s-nongpu.json
vi definitions/containers/execution-configs/k8s-gpu.json
```

Review these areas:

| File | Purpose |
|---|---|
| `settings.json` | Shared container settings and default execution-config selections. |
| `build-configs/*.json` | Image build settings, registry, builder, and image names. |
| `execution-configs/*.json` | Kubernetes execution settings, namespace, resources, node selectors, and access controls. |

Replace dummy registry values, namespaces, groups, resource requests, and node selectors with values for your DSS environment.

## Apply

Merge all local container definitions as the DSS Linux account:

```bash
python3 dss_configure.py --configure-containers
```

## Behavior

- The command validates the local definitions, then checks DSS for any image build, execution configuration, or selected default execution configuration.
- When one is present, it returns `already_exists` and exits successfully without saving container settings or adding missing definitions. Make subsequent changes in the DSS GUI.
- When none are present, it applies the initial definitions and saves a private backup of the previous settings.
- The command does not build images, push images, attach clusters, or run workloads.

## Validation Notes

- Build and default execution references must resolve within existing or supplied container configurations.
- Memory requests and limits must be valid for DSS and Kubernetes.
- Node selectors are optional; add them only when your cluster requires them.
- Backups are private and may contain sensitive settings.
- Raw configuration bodies and secret values are not logged.

## Related Files

- Templates: `examples/containers/`
- Local definitions: `definitions/containers/`
- Docker image builds: `../docker/README.md`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
