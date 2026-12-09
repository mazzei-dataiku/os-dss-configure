# Cluster definitions

To prepare missing local definitions and display edit/run instructions automatically:

```bash
python3 dss_configure.py --enable clusters
```

Existing files are preserved. This only prepares templates; it does not apply DSS settings. The manual copy steps below remain available.

Examples: `examples/clusters/`. Your files: `definitions/clusters/` (Git-ignored).

From the toolkit root, as the DSS Linux account:

```bash
mkdir -p definitions/clusters
cp examples/clusters/example-eks.json definitions/clusters/my-eks.json
# Edit definitions/clusters/my-eks.json for your existing cluster.
python3 dss_configure.py --add-cluster my-eks
```

Replace `my-eks` with a filename for your cluster. Names containing spaces are not supported; use letters, numbers, hyphens, underscores, or periods.

Edit these JSON values:

| Field | Meaning |
|---|---|
| `name` | New DSS display name; must not already exist in DSS. |
| `params.config.clusterId` | Name of the existing AWS EKS cluster. |
| `params.config.connectionInfo.inlinedConfig.region` | AWS region containing that cluster. |

Keep `type` as `pycluster_eks-clusters_attach-eks-cluster` and `architecture` as `KUBERNETES`. DSS must be running and the EKS plugin installed. This command registers a DSS attachment definition and then tries Start/Attach once. It does not create a new AWS cluster. If attachment fails or remains uncertain, registration stays successful and a diagnostic warning is logged/printed; correct the definition in the GUI if needed. Existing definitions are refused without modification, deletion, or an automatic attach attempt.

The filename selects your JSON; it is separate from the DSS display name and AWS cluster name. A `.json` suffix on the command's selector is optional. Local files survive pulls. Edit your local copy rather than the tracked example. Existing files under the old `definitions/clusters/local/` folder are preserved and still work with `--add-cluster local/<name>`; a bare name also finds them when no direct definition exists. No automatic migration is performed.

Do not paste a full running cluster export here. Generated state, certificates, kubeconfig paths, access controls, and runtime metadata are not supported create fields. Keep credentials out of tracked examples. See the [main README](../../README.md) for validation and failure handling.

## Retry after GUI corrections

No second command is needed for a newly registered definition: `--add-cluster` already tries attachment. For an existing definition or a later retry, use the returned **DSS cluster_id**, not this definition's filename:

```bash
# Replace with the cluster_id returned during registration.
python3 dss_configure.py --attach-cluster dss-configure-demo-eks
```

This uses the current GUI settings, checks the attachment type/state, and makes at most one Start/Attach request. The same guarded attempt runs automatically after successful registration. RUNNING clusters are skipped; transitioning clusters are left alone. Failures/in-progress or uncertain results warn in the run log. For `--add-cluster`, registration remains successful (exit zero) despite attachment warnings. A standalone `--attach-cluster` warning returns nonzero. Registration errors and key-cleanup failures still return nonzero. The command does not delete or rewrite the definition, retry, stop/detach, or submit workloads. Correct the existing definition in Administration > Clusters and inspect its operation state before explicitly retrying the same ID. Known failure patterns produce diagnostic hints without logging arbitrary provider bodies or credentials. See the [main README](../../README.md) for request timeouts and outcome handling.
