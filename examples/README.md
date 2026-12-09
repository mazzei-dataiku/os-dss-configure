# Examples

All shared examples live here. Copy a JSON example into the matching object's `definitions/<object>/local/` directory before adding your instance-specific values. Those local files are ignored by Git.

| Example | Instructions |
|---|---|
| `config.example.json` | Run `python3 setup_config.py` from the toolkit root; it maintains the root `config.json`. |
| `connections/example-snowflake.json` | [Connection definitions](../definitions/connections/README.md) |
| `clusters/example-eks.json` | [Cluster definitions](../definitions/clusters/README.md) |
| `cgroups/example-cgroups-v2.json` | [Cgroup definitions](../definitions/cgroups/README.md) |
| `fleet-manager/*.yml` | Optional FM startup-action adapters; edit/register them through the appropriate FM template. |

Examples are tracked and may change after pulls. Do not store customer credentials or edit shared examples as your working configuration.
