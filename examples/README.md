# Examples

All shared examples live here. Copy a JSON example into the matching object's `definitions/<object>/` directory before adding your instance-specific values. The entire `/definitions/` directory is ignored by Git. Each object directory here contains its README and example JSON.

| Example | Instructions |
|---|---|
| `config.example.json` | Run `python3 setup_config.py` from the toolkit root; it maintains the root `config.json`. |
| `messaging_channels/example-*.json` | [SMTP, Teams, and Slack channels](messaging_channels/README.md) |
| `connections/example-snowflake.json` | [Connection definitions](connections/README.md) |
| `containers/` | [Container image build, execution, and shared settings](containers/README.md) |
| `spark/` | [Spark image build, execution, and shared settings](spark/README.md) |
| `docker/example-*.json` | [Docker builds and CDN sources](docker/README.md) |
| `plugins/example-install-list.json` | [Plugin installation list](plugins/README.md) |
| `clusters/example-eks.json` | [Cluster definitions](clusters/README.md) |
| `cgroups/example-cgroups-v2.json` | [Cgroup definitions](cgroups/README.md) |
| `fleet-manager/*.yml` | Optional FM startup-action adapters; edit/register them through the appropriate FM template. |

Examples are tracked and may change after pulls. Do not store customer credentials or edit shared examples as your working configuration.
