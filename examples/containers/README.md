# Container configuration

Copy the tracked examples into private, Git-ignored `definitions/containers/`. Run from the toolkit root as the DSS Linux account while DSS is running:

```bash
git pull
mkdir -p definitions/containers/build-configs definitions/containers/execution-configs
cp -n examples/containers/build-configs/*.json definitions/containers/build-configs/
cp -n examples/containers/execution-configs/*.json definitions/containers/execution-configs/
cp -n examples/containers/settings.json definitions/containers/settings.json
# Replace the dummy ECR registry and review execution settings/defaults.
vi definitions/containers/build-configs/default-image-build.json
python3 dss_configure.py --configure-containers
```

`cp -n` preserves existing local definitions. Edit your local copies; pulling new examples does not rewrite them. These commands configure DSS; image builds and workload tests are separate operations.

## Three parts

```text
definitions/containers/
├── settings.json
├── build-configs/
│   └── default-image-build.json
└── execution-configs/
    ├── k8s-nongpu.json
    └── k8s-gpu.json
```

Each build/execution file contains one raw DSS object, not an array or a `containerSettings` wrapper. The object's `name` identifies it in DSS; the filename is just organization. All direct `*.json` files in those two directories are loaded in filename order. Duplicate object names/property keys are rejected. `settings.json` is optional and contains shared fields directly from `containerSettings`, excluding `buildConfigs` and `executionConfigs`. At least one nonempty settings object or named definition must exist. Nothing is automatically loaded from `examples/`.

| Example | Purpose |
|---|---|
| `build-configs/default-image-build.json` | `EXEC` base image type, Docker builder, ECR pre-push mode. Replace `000000000000.dkr.ecr.us-west-2.amazonaws.com` with your registry. Credentials come from your existing DSS/host ECR setup. |
| `execution-configs/k8s-nongpu.json` | Kubernetes execution using `default-image-build`; all workload types, usable by all users, per-user namespaces. |
| `execution-configs/k8s-gpu.json` | Same resource settings, plus `nvidia.com/gpu` custom limit `"1"`. |
| `settings.json` | Selects `k8s-nongpu` for general, visual recipe, and exporter execution defaults. These selections affect instance defaults; omit this file if you only want named configs. |

Both execution examples use literal `dssns-${dssUserLogin}`, namespace creation/compliance, memory request/limit **500/2000 MB**, and CPU request/limit **0.5/2**. The toolkit preserves the DSS user expression. Namespace labels and other Kubernetes options can be edited in the local objects. The GPU limit does not install GPU drivers or a Kubernetes device plugin.

## Memory requests and limits

The requested examples use a **500 MB memory request** and **2000 MB limit**. Kubernetes schedules against the request, so these pods can consume up to four times their scheduled memory budget. When many pods grow above their requests, nodes can experience memory pressure and evictions or OOM events. The gap alone does not immediately kill a pod; exceeding its own memory limit can cause an OOM kill independently.

For more conservative scheduling, set `memRequestMB` equal to `memLimitMB`, sized for the workload's actual requirements. For example, if a 2000 MB budget is appropriate for a job, use **2000/2000** in its local execution JSON. The shipped **500/2000** values remain as originally requested; the tool validates request <= limit but does not automatically align them. This guidance concerns memory; a higher CPU limit than request can be a deliberate bursting choice.

After editing either or both local container execution configs, rerun `python3 dss_configure.py --configure-containers`. Equal memory requests and limits do not prevent a workload from exhausting its own limit, and do not alone establish Kubernetes Guaranteed QoS when other resource settings differ.

References: [Kubernetes resource management](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/), [pod QoS requirements](https://kubernetes.io/docs/concepts/workloads/pods/pod-qos/).

## Optional node selector

`kubernetesRuntimeConfig.nodeSelector` is explicitly `""` so no node selector is active initially. Keep it a string, not JSON `null`. To pin a local execution config to a worker pool, change that field, for example:

```json
"nodeSelector": "nodeSelector:\n  workerType: nongpu"
```

For your GPU pool, the value could use `workerType: gpu`, matching actual node labels. These are optional site choices, not active selectors in the examples.

## Merge and API behavior

`--configure-containers` reads `client.get_general_settings().get_raw()`, changes only `containerSettings`, and calls `settings.save()`. Before saving, it validates build references and default execution references against the combined existing/new configurations, checks for concurrent changes, and backs up the previous section under `${data_dir}/local/dss_configure/backups/` with `0600` permissions. It then reads back the saved section. The existing temporary admin-key lifecycle handles authentication and cleanup.

Build/execution objects merge by `name`. Dictionaries merge recursively, preserving unspecified fields and unrelated named configs. Explicit scalar values update matching fields, including empty strings. Property/resource lists such as `properties`, `customLimits`, and `customRequests` merge by `key`; an empty list adds nothing and does not delete existing entries. Other supplied lists, such as `allowedGroups` and registry `pushConfigs`, replace that field on the selected object. Omitting a file does not delete a DSS configuration. An identical rerun returns `unchanged` without another save or backup.

The command updates explicit fields on matching names; it is not create-only. Review local JSON before rerunning against existing configs. Invalid references, duplicate names/keys, malformed resource values, and detected concurrent changes abort saving. A failed save/read-back can have an uncertain outcome; inspect DSS and the private backup before retrying. No automatic rollback occurs.

Shared options in `settings.json` may include CDE settings, automatic rebuild settings, image-build concurrency, generic execution overrides, and default webapp exposition settings, using their DSS-exported keys. The initial example includes only default execution selections; other settings are preserved.

The existing `definitions/docker/` feature builds base images through `dssadmin`. This feature saves DSS image build/execution configurations. It does not build/push images, attach/provision clusters, select a default cluster, change Docker tags, install software, or launch workloads. Verify the intended attached cluster, registry access, images, and execution with the GUI's test operations separately. Tests used fake clients; no live DSS or Kubernetes operation was performed during development.

Reference: [DSS general settings API](https://developer.dataiku.com/latest/api-reference/python/other-administration.html#dataikuapi.dss.admin.DSSGeneralSettings).
