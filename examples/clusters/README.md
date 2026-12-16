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
- An existing cluster returns `already_exists` and its current DSS state without sending Start/Attach. DSS uses `NONE` for a stopped cluster.
- Attachment failures after registration are reported as warnings so GUI corrections can be made afterward.
- `--attach-cluster` retries Start/Attach for an existing DSS cluster selected by local definition name.
- Direct DSS cluster IDs are also accepted. An already running cluster returns `already_running`. A failed attach exits with an error. A missing DSS registration exits with the command to register and start the cluster.
- The command does not provision AWS infrastructure or install the EKS plugin.
- Names containing spaces are not supported; use letters, numbers, hyphens, underscores, or periods.

## Managed EKS reference

[example-managed-eks.json](example-managed-eks.json) illustrates the EKS plugin's **Create EKS cluster** type. Use it as a reference for the DSS UI or a future API workflow. The current CLI accepts the existing-EKS attachment type only.

In DSS Administration > Clusters, select **Create EKS cluster**. Configure the AWS connection, private subnets in two Availability Zones in the same VPC, a security group, and the initial node pool. Replace the example resource IDs with settings for your account. The example leaves the inline AWS connection settings empty, matching the managed export. Configure the AWS identity and region for the DSS runtime or select an EKS plugin connection preset. The example defines one initial node pool. Add entries to `nodePools` for additional pools. See [Dataiku's managed EKS guide](https://doc.dataiku.com/dss/latest/containers/eks/managed.html).

A DSS export with type `pycluster_eks-clusters_attach-eks-cluster` describes attachment to the AWS cluster named in `params.config.clusterId`. Use the managed example for provisioning inputs. The export's `state`, `data`, permissions, and generated execution settings describe the registered instance and should be left out of a create definition. To confirm the managed payload for your plugin version, save an unstarted **Create EKS cluster** definition in DSS and inspect its `params.config`.

The API workflow has two calls. `DSSClient.create_cluster()` registers the managed definition in DSS. Calling `start()` on the returned cluster provisions AWS resources. Allow for provisioning time and AWS charges, and inspect DSS and AWS state before retrying a timed-out start. Verify the provider-specific settings against the installed EKS plugin version. See the [Dataiku cluster API guide](https://developer.dataiku.com/latest/concepts-and-examples/clusters.html).

## Related Files

- Template: `examples/clusters/example-eks.json`
- Local definitions: `definitions/clusters/`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
