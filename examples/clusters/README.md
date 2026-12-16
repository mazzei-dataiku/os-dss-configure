# Cluster Definitions

Use this guide to register an existing Amazon EKS cluster in DSS and attempt one Start/Attach operation.

## Prepare Files

```bash
python3 dss_configure.py --enable clusters
```

This copies the missing template into `definitions/clusters/` and preserves existing local files.

Manual equivalent:

```bash
mkdir -p definitions/clusters
cp -n examples/clusters/example-eks.json definitions/clusters/my-eks.json
```

## Edit

Edit the local cluster definition before applying it:

```bash
vi definitions/clusters/my-eks.json
```

Review these values:

| Field | Purpose |
|---|---|
| `name` | DSS cluster display name to create. |
| `type` | DSS cluster type. The example targets existing EKS clusters. |
| `architecture` | DSS cluster architecture. |
| `params.config.clusterId` | Existing AWS EKS cluster name. |
| `params.config.region` | AWS region for the EKS cluster. |

## Apply

Register the cluster and attempt attachment as the DSS Linux account:

```bash
python3 dss_configure.py --add-cluster my-eks
```

Retry attachment later with the same local definition name:

```bash
python3 dss_configure.py --attach-cluster my-eks
```

## Behavior

- `--add-cluster` creates the DSS cluster object, then tries one Start/Attach operation.
- Attachment failures are reported as warnings so GUI corrections can be made afterward.
- `--attach-cluster` retries Start/Attach for an existing DSS cluster selected by local definition name.
- Direct DSS cluster IDs remain accepted for compatibility.
- The command does not provision AWS infrastructure or install the EKS plugin.
- Names containing spaces are not supported; use letters, numbers, hyphens, underscores, or periods.

## Related Files

- Template: `examples/clusters/example-eks.json`
- Local definitions: `definitions/clusters/`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
