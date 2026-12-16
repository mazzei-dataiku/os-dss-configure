# Automation Guide

Use this guide when you want a reusable DSS Configure baseline that can be applied by production automation with deployment-specific values and secrets injected at runtime.

The recommended pattern is:

1. Prepare a reusable baseline once.
2. Store that baseline as a private versioned artifact.
3. Download a fresh working copy for each deployment run.
4. Inject environment-specific JSON values.
5. Read secrets from your pipeline or secret manager into environment variables.
6. Run DSS Configure with `--get-pass ENV_VARIABLE`.

This keeps the reusable baseline free of plaintext secrets while still allowing DSS Configure to encrypt credentials with the target DSS instance before creating resources.

## Prepare a Baseline

Run these commands as the DSS service account on a prepared DSS host:

```bash
cd /data/dataiku/os-dss-configure
git pull --ff-only

python3 dss_configure.py --setup
python3 dss_configure.py --enable messaging-channels
```

Edit the local SES channel definition:

```bash
vi definitions/messaging_channels/corporate-ses.json
```

A reusable baseline can contain deployment placeholders and an empty secret field:

```json
{
  "channel_type": "aws-ses-mail",
  "channel_id": "__SES_CHANNEL_ID__",
  "channel_configuration": {
    "accessKey": "__SES_ACCESS_KEY_ID__",
    "secretKey": "",
    "regionOrEndpoint": "__AWS_REGION__",
    "useCurrentUserAsSender": true,
    "sender": "__SES_SENDER__",
    "authorizedDomain": "__AUTHORIZED_DOMAIN__"
  }
}
```

Prepare other local definitions the same way. Keep password, secret key, and webhook fields empty in the reusable baseline.

Package the toolkit plus local baseline configuration into a private artifact:

```bash
cd /data/dataiku/os-dss-configure

tar --exclude='__pycache__' \
  -czf /tmp/dss-configure-baseline-v1.tar.gz \
  dss_configure.py src examples README.md config.json definitions

aws s3 cp \
  /tmp/dss-configure-baseline-v1.tar.gz \
  s3://YOUR_PRIVATE_BUCKET/dss-configure/baseline-v1.tar.gz \
  --sse AES256
```

Use a versioned artifact name so production automation can select a known baseline.

## Apply From Automation

The following example downloads a fresh working copy, injects deployment values, retrieves an SES secret access key from AWS Secrets Manager, and creates the messaging channel.

Run it as the DSS service account, with AWS CLI access already configured:

```bash
#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077

export DSS_DATA_DIR="/data/dataiku/dss_data"
export DSS_PORT="10000"

export DSS_SES_CHANNEL_ID="corporate-ses"
export DSS_SES_ACCESS_KEY_ID="YOUR_AWS_ACCESS_KEY_ID"
export DSS_SES_REGION="us-west-2"
export DSS_SES_SENDER="no-reply@example.com"
export DSS_SES_DOMAIN="example.com"

BASELINE_S3="s3://YOUR_PRIVATE_BUCKET/dss-configure/baseline-v1.tar.gz"
RUN_DIR=$(mktemp -d /data/dataiku/dss-configure-run.XXXXXX)

aws s3 cp "$BASELINE_S3" "$RUN_DIR/baseline.tar.gz" --only-show-errors
tar -xzf "$RUN_DIR/baseline.tar.gz" -C "$RUN_DIR"
cd "$RUN_DIR"

python3 - <<'PY'
import json
import os
from pathlib import Path

config_path = Path("config.json")
config = json.loads(config_path.read_text())
config["data_dir"] = os.environ["DSS_DATA_DIR"]
config["port"] = int(os.environ["DSS_PORT"])
config_path.write_text(json.dumps(config, indent=2) + "\n")

channel_path = Path("definitions/messaging_channels/corporate-ses.json")
channel = json.loads(channel_path.read_text())
channel["channel_id"] = os.environ["DSS_SES_CHANNEL_ID"]

settings = channel["channel_configuration"]
settings["accessKey"] = os.environ["DSS_SES_ACCESS_KEY_ID"]
settings["regionOrEndpoint"] = os.environ["DSS_SES_REGION"]
settings["sender"] = os.environ["DSS_SES_SENDER"]
settings["authorizedDomain"] = os.environ["DSS_SES_DOMAIN"]
settings["secretKey"] = ""

channel_path.write_text(json.dumps(channel, indent=2) + "\n")
PY

trap 'unset DSS_SES_SECRET_KEY' EXIT

DSS_SES_SECRET_KEY=$(aws secretsmanager get-secret-value \
  --secret-id "production/dataiku/ses-secret-access-key" \
  --region "$DSS_SES_REGION" \
  --query SecretString \
  --output text)
export DSS_SES_SECRET_KEY

python3 dss_configure.py \
  --add-messaging-channel corporate-ses \
  --get-pass DSS_SES_SECRET_KEY

unset DSS_SES_SECRET_KEY

printf 'Run workspace and logs retained at: %s\n' "$RUN_DIR"
```

The Secrets Manager entry in this example must contain the SES secret access key as a plain `SecretString`, not a JSON object. The execution identity needs permission to retrieve that secret.

## Other Secret Sources

For a manual test, populate the same variable interactively:

```bash
read -rsp 'AWS SES secret key: ' DSS_SES_SECRET_KEY
echo
export DSS_SES_SECRET_KEY
```

For a pipeline that already injects the variable:

```bash
: "${DSS_SES_SECRET_KEY:?Pipeline must supply DSS_SES_SECRET_KEY}"
export DSS_SES_SECRET_KEY
```

Then run the same DSS Configure command:

```bash
python3 dss_configure.py \
  --add-messaging-channel corporate-ses \
  --get-pass DSS_SES_SECRET_KEY
```

Pass the variable name to `--get-pass`, without `$`. Use `--pass` only for interactive prompting.

## Security Notes

- `config.json` and `definitions/` are Git-ignored by this repository, but a packaged baseline can include them intentionally.
- Keep baseline artifacts in a private, access-controlled location such as a restricted S3 bucket.
- Keep reusable baselines separate from completed run workspaces.
- DSS Configure encrypts the supplied secret and saves ciphertext into the working JSON before creating the resource.
- The encrypted ciphertext is specific to the target DSS instance.
- The local DSS encryption utility briefly receives plaintext as a local process argument.
- `set +x` prevents shell tracing from printing commands and environment values.
- Run logs are retained under the run workspace and should be protected like operational artifacts.

## Behavior Notes

- Messaging channel creation is create-only. If the channel already exists, DSS Configure refuses to modify it.
- This workflow is best suited for initial provisioning of each DSS instance.
- It does not reconcile existing channels or rotate credentials in place.
- Use fresh run directories so previous encrypted outputs and logs are not mixed with the reusable baseline.
