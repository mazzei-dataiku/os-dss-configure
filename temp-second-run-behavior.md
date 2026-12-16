# Second-Run Behavior Notes

Assuming “run each example” means run the feature’s documented `--enable ...` command and then its apply command, this summarizes what happens when each example workflow is run twice.

## Cgroups

- `--enable cgroups`: Safe to rerun. Keeps existing `definitions/cgroups/cgroups-v2.json`; no duplicate files.
- `--configure-cgroups`: Idempotent if DSS already matches. Returns `status: unchanged`; does not create another config.
- If DSS cgroup settings differ, it merges/updates `cgroupSettings` and creates a private backup.

## Clusters

- `--enable clusters`: Safe to rerun. Keeps existing `definitions/clusters/my-eks.json`.
- `--add-cluster my-eks`: Fails on second run if a DSS cluster with the same name or ID exists; no duplicate is created.
- `--attach-cluster my-eks`: Retry operation, not a create. It resolves the definition to the registered DSS cluster and attempts guarded Start/Attach. If already running, returns `already_running`; otherwise may attempt one attach or warn.

## Connections

- `--enable connections`: Safe to rerun. Keeps existing `definitions/connections/my-snowflake.json`.
- `--add-connection my-snowflake`: Fails on second run if the connection already exists; no update, duplicate, or delete.
- With `--pass` or `--get-pass`, existing connection is detected before prompting/encrypting, so the local JSON should not be rewritten on the second run.

## Containers

- `--enable containers`: Safe to rerun. Keeps existing files under `definitions/containers/`.
- `--configure-containers`: Merge/idempotent. If DSS already matches, returns `status: unchanged`; no duplicate configs.
- If local JSON differs from DSS, it updates matching build/execution configs by `name`, merges keyed lists, preserves omitted fields, and creates a backup. It does not delete removed local items.

## Docker

- `--enable docker`: Safe to rerun. Keeps existing Docker definition JSON files.
- `--build-base-image NAME`: Not a DSS config merge. Running twice rebuilds/loads the same image tag again unless Docker/DSS rejects or overwrites at the engine/registry layer.
- It prevents two different local definitions from targeting the same expanded tag, but it does not skip because the selected image tag already exists.

## Messaging Channels

- `--enable messaging-channels`: Safe to rerun. Keeps existing channel definition files.
- `--add-messaging-channel NAME`: Fails on second run if the channel already exists; no update, duplicate, test message, or delete.
- With `--pass` or `--get-pass`, existing channel is detected before prompting/encrypting, so the local JSON should not be rewritten on the second run.

## Plugins

- `--enable plugins`: Safe to rerun. Keeps `definitions/plugins/install_list.json`.
- `--install-plugins`: Mostly idempotent. Installed plugins are skipped as `already_installed`.
- If a plugin already has a code environment configured, it is preserved as `already_configured`. If missing, it may create/assign one.

## Spark

- `--enable spark`: Safe to rerun. Keeps existing files under `definitions/spark/`.
- `--configure-spark`: Merge/idempotent. If DSS already matches, returns `status: unchanged`; no duplicate configs.
- If local JSON differs, it updates matching configs by `name`, reconciles supplied driver host entries, preserves omitted fields, and creates a backup. It does not delete removed local items.

## Rule Of Thumb

- `--enable ...`: safe to rerun; copies missing files only.
- `--add-connection`, `--add-messaging-channel`, `--add-cluster`: create-only; second run errors if the object already exists.
- `--configure-containers`, `--configure-spark`, `--configure-cgroups`, `--configure-mus`: merge/idempotent; unchanged if already applied.
- `--install-plugins`: ensure/idempotent; skips installed/configured items.
- `--build-base-image`: repeatable build action, not idempotent in the same “unchanged” sense.
- `--attach-cluster`: explicit retry action; no create/update of local JSON.
