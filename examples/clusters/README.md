# Cluster definitions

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

Keep `type` as `pycluster_eks-clusters_attach-eks-cluster` and `architecture` as `KUBERNETES`. DSS must be running and the EKS plugin installed. This command registers a DSS attachment definition; it does not create an AWS cluster or call Start/Attach. Existing definitions are not modified or deleted.

The filename selects your JSON; it is separate from the DSS display name and AWS cluster name. A `.json` suffix on the command's selector is optional. Local files survive pulls. Edit your local copy rather than the tracked example. Existing files under the old `definitions/clusters/local/` folder are preserved and still work with `--add-cluster local/<name>`; a bare name also finds them when no direct definition exists. No automatic migration is performed.

Do not paste a full running cluster export here. Generated state, certificates, kubeconfig paths, access controls, and runtime metadata are not supported create fields. Keep credentials out of tracked examples. See the [main README](../../README.md) for validation and failure handling.
