# Spark configuration

To prepare missing local definitions and display edit/run instructions automatically:

```bash
python3 dss_configure.py --enable spark
```

Existing files are preserved. This only prepares templates; it does not apply DSS settings. The manual copy steps below remain available.

Tracked examples live here; instance-specific files belong in Git-ignored `definitions/spark/`. Run from the toolkit root as the DSS Linux account while DSS is available:

```bash
git pull
mkdir -p definitions/spark/build-configs definitions/spark/execution-configs
cp -n examples/spark/build-configs/*.json definitions/spark/build-configs/
cp -n examples/spark/execution-configs/*.json definitions/spark/execution-configs/
cp -n examples/spark/settings.json definitions/spark/settings.json
# Replace the dummy ECR registry and review the Spark settings/defaults.
vi definitions/spark/build-configs/default-image-build.json
python3 dss_configure.py --configure-spark
```

`cp -n` preserves existing local files. The command reads all direct `*.json` files in the two configuration directories plus the optional shared `settings.json`. Each named file contains one DSS configuration object; `settings.json` contains shared `sparkSettings` fields directly. Files are not wrapped in the full general-settings object. No examples are applied implicitly.

```text
definitions/spark/
├── settings.json
├── build-configs/
│   └── default-image-build.json
└── execution-configs/
    └── k8s-spark.json
```

## Examples

`default-image-build` uses `baseImageType: "SPARK"`, Docker building, and dummy ECR destination `000000000000.dkr.ecr.us-west-2.amazonaws.com`. Replace that destination before applying. It is separate from the container build configuration of the same name; references are resolved within the Spark section.

`k8s-spark` references `default-image-build`, enables managed Kubernetes with namespace `dssns-${dssUserLogin}`, namespace creation/compliance, and `DYNAMIC_SERVICE_ACCOUNT` authentication. The DSS user expression is preserved literally. Spark Kubernetes resource values retain the exported `-1` defaults; the container example's 2000 MB limit is not imposed on the 3 GB Spark executor configuration.

The Spark `conf` list follows the supplied sample:

| Key | Value |
|---|---|
| `spark.executor.memory` | `"3g"` |
| `spark.sql.shuffle.partitions` | `"40"` |
| `spark.kubernetes.memoryOverheadFactor` | `"0.99"` |
| `spark.port.maxRetries` | `"200"` |
| `spark.driver.host` | `"__LOCAL_PRIVATE_IP__"`, resolved before saving |
| `spark.dku.driver.host` | `"__LOCAL_PRIVATE_IP__"`, resolved before saving |

These values reproduce the requested example, rather than choosing memory/partition sizing for every workload. Managed cloud credentials are enabled for AWS in this example, matching the supplied export; review the scope described below before applying.

`settings.json` enables Spark and selects `k8s-spark` for Jupyter, SEK, interactive, and new Spark engine defaults, following the exported field structure. Omit that file if you only want named configurations. Other Spark shared settings, such as extra JARs, environment variables, native processors, generic execution overrides, and YARN settings, may be supplied using their exported keys.

## Managed cloud credentials

Configure these per execution config, in `definitions/spark/execution-configs/k8s-spark.json`. They are not root `config.json` settings. The existing API merge supports `cloudCredentialsSettings`; no new command or passwords in this object are needed.

The baseline example matches the supplied AWS configuration:

```json
"cloudCredentialsSettings": {
  "enabled": true,
  "aws": {
    "mode": "ANY_MATCH",
    "connections": [],
    "provideGlueClientCredential": true
  },
  "azure": {
    "mode": "NONE",
    "connections": [],
    "provideGlueClientCredential": true
  },
  "gcp": {
    "mode": "NONE",
    "connections": [],
    "provideGlueClientCredential": true
  }
}
```

`aws.mode: "ANY_MATCH"` represents **From any AWS connection**. The empty `connections` list does not mean AWS credentials are disabled in this mode; it is not a fixed connection selection. `provideGlueClientCredential` follows the supplied export. Azure and GCP remain disabled by `mode: "NONE"`. The example contains no AWS access keys or secrets; DSS uses the credentials provided by its configured connections. This does not create connections, configure IAM policies, or grant AWS permissions.

To disable managed injection entirely, set `cloudCredentialsSettings.enabled` to `false`. To disable only AWS, set `aws.mode` to `"NONE"`. For other selection modes, use the exact values from your DSS export/GUI; structural validation checks types, while the installed DSS validates provider mode support.

Existing local files are preserved by `git pull` and `cp -n`. If you copied the earlier example with `enabled: false`, update that block in your local execution JSON, keeping the rest of your file and edited ECR build configuration:

```bash
git pull
vi definitions/spark/execution-configs/k8s-spark.json
python3 dss_configure.py --configure-spark
```

The merge preserves unspecified provider fields and replaces an explicitly supplied `connections` list. Booleans must be JSON booleans, provider configurations must be objects, modes must be nonempty strings, and connection selections must be lists of nonempty connection names. The same checks run on the final merged execution config before saving. No credentials or property values are logged.

Reference: [Dataiku Spark on EKS example using managed AWS credentials](https://developer.dataiku.com/latest/tutorials/data-engineering/spark-rapids/index.html).

## Optional worker selector

The initial example has no `spark.kubernetes.node.selector.workerType` entry. JSON has no comments, so add this object to the local execution config's `conf` array only when needed:

```json
{
  "key": "spark.kubernetes.node.selector.workerType",
  "value": "nongpu",
  "isFinal": false,
  "secret": false
}
```

Use the actual worker label for your cluster. Existing properties omitted from your file are preserved; omission does not remove an existing selector.

## Driver host validation

Only `spark.driver.host` and `spark.dku.driver.host` lines explicitly present in your local execution definitions are reconciled. Missing lines are not inserted automatically. For each supplied line:

1. Keep a usable IPv4 address bound to this node, or a DNS name resolving exclusively to usable IPv4 addresses bound to this node.
2. Replace an old/nonlocal address, unresolved DNS name, empty value, loopback/unspecified value, or `__LOCAL_PRIVATE_IP__` marker with this host's detected private IPv4 address.
3. Stop without saving if replacement is necessary and the private address is ambiguous or cannot be determined.

Detection requires Linux `iproute2`. It inventories active IPv4 addresses, ignores loopback and common Docker/CNI bridge interfaces, and prefers primary RFC1918 addresses on the lowest-metric default-route interface. A preferred route source disambiguates multiple addresses when available. Without a usable default route, a single private candidate can be used; multiple candidates cause an error. DNS and `ip` subprocesses use `command_timeout`. No external HTTP/IP discovery or cloud metadata service is used.

For multiple interfaces, supply an address or DNS name verified to belong to the intended DSS interface; valid supplied values are retained even when automatic selection would be ambiguous. Detection checks host ownership, not Kubernetes-to-DSS routing, firewall rules, or driver port access. IPv6-only hosts are not supported by this first implementation. The DSS backend must remain reachable from the Kubernetes executors; verify actual connectivity with a workload test.

Corrections are saved in DSS through the API, not written back to local JSON. This lets placeholders remain reusable after VM replacement or moving an EBS-backed data directory. The log/result records whether each property was preserved/refreshed without dumping host strings, property values, or configuration bodies.

## API and merge behavior

`--configure-spark` uses the same [merge/backup/read-back behavior as containers](../containers/README.md#merge-and-api-behavior), changing only `sparkSettings` through `get_general_settings()` and `save()`. Objects merge by `name`; `conf` and other keyed property lists merge by `key`. Explicit values update existing matching entries, omitted fields/configs survive, and there is no deletion operation. Build and default execution references must resolve within the existing/new Spark configurations. Identical reruns do not save again. Local definitions are never overwritten by a pull or this command.

Backups are private and may contain sensitive settings. Raw API exceptions and configuration bodies are not logged. A save/read-back error requires inspecting DSS before retrying; no rollback is attempted. Temporary admin keys are cleaned up on success and handled failures.

Saving these definitions does not install Spark, build/push images, attach a cluster, change default cluster selection, or launch a Spark job. Complete those prerequisites and test execution separately. Development verification used fake clients/network responses; no live DSS/Kubernetes changes or DNS queries were made by the tests.

References: [DSS general settings API](https://developer.dataiku.com/latest/api-reference/python/other-administration.html#dataikuapi.dss.admin.DSSGeneralSettings), [Spark driver connectivity](https://doc.dataiku.com/dss/latest/containers/troubleshooting.html#spark-on-kubernetes).
