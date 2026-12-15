# Messaging channel definitions

To prepare missing local definitions and display edit/run instructions automatically:

```bash
python3 dss_configure.py --enable messaging-channels
```

Existing files are preserved. This only prepares templates; it does not apply DSS settings. The manual copy steps below remain available.

Tracked examples live here. Private JSON files go under `definitions/messaging_channels/`, which is entirely Git-ignored. Run as the DSS Linux account while DSS is available.

## SMTP email

From the toolkit root:

```bash
git pull
mkdir -p definitions/messaging_channels
cp -n examples/messaging_channels/example-smtp.json definitions/messaging_channels/corporate-smtp.json
# Edit your local JSON: channel_id, SMTP host/port, sender, domain, and login.
vi definitions/messaging_channels/corporate-smtp.json
python3 dss_configure.py --add-messaging-channel corporate-smtp --pass
```

The filename selects the JSON; `channel_id` is the actual DSS ID. Change the demo ID to your intended ID, for example `corporate-smtp`. A `.json` suffix is optional. Existing IDs are refused without modification or deletion. `cp -n` preserves an existing local file.

The SMTP example uses port 587 with `useTLS: true` and `useSSL: false`, a fixed sender, and an empty password. Set these values for your mail service. `authorizedDomain` is a comma-separated string restricting recipient domains. Additional SMTP settings, such as `sessionProperties`, pass through inside `channel_configuration`.

## Email through Amazon SES

The SES definition uses `channel_type: "aws-ses-mail"` and explicit AWS credentials:

```bash
git pull
python3 dss_configure.py --enable messaging-channels
vi definitions/messaging_channels/corporate-ses.json
python3 dss_configure.py --add-messaging-channel corporate-ses --pass
```

`--enable` adds the missing SES file while preserving existing SMTP/Teams/Slack files. To copy just SES manually:

```bash
mkdir -p definitions/messaging_channels
cp -n examples/messaging_channels/example-ses.json definitions/messaging_channels/corporate-ses.json
```

The tracked example contains:

```json
{
  "channel_type": "aws-ses-mail",
  "channel_id": "dss-configure-demo-ses",
  "channel_configuration": {
    "accessKey": "YOUR_AWS_ACCESS_KEY_ID",
    "secretKey": "",
    "regionOrEndpoint": "us-west-2",
    "useCurrentUserAsSender": true,
    "sender": "no-reply@example.com",
    "authorizedDomain": "example.com"
  }
}
```

Edit `channel_id`, the AWS access key ID, region/custom endpoint, sender, and recipient domain in your local copy. `useCurrentUserAsSender: true` selects the triggering user's email, with `sender` as the fallback. SES does not require the SMTP `host`/`port` fields. The secret starts empty; `--pass` prompts for the **AWS SES secret access key**, invokes local DSS encryption, and saves ciphertext into `channel_configuration.secretKey` before creation. `accessKey` remains the access key ID supplied in JSON. Neither key is printed/logged or compared against potentially masked server values during read-back.

For automation, supply the secret through an exported variable (Bash):

```bash
read -rsp 'AWS SES secret key: ' DSS_SES_SECRET_KEY; echo
export DSS_SES_SECRET_KEY
python3 dss_configure.py --add-messaging-channel corporate-ses --get-pass DSS_SES_SECRET_KEY
unset DSS_SES_SECRET_KEY
```

The exported DSS object shape (`id`, `type`, `configuration`, `permissions`) is converted into our three create fields: `channel_id`, `channel_type`, and `channel_configuration`. Do not paste the entire exported object into the definition. The example uses the API's default all-user channel access, corresponding to the supplied all-users permission entry; explicit permission configuration remains outside this command. Tracked examples contain no real access keys or instance-specific ciphertext. For another DSS instance, re-enter the original secret there to encrypt it locally.

Creation saves configuration; it does not send email, configure AWS permissions, or verify SES delivery. Verify delivery separately in DSS with the intended AWS identity and region.

Reference: [Dataiku SES channel creator](https://developer.dataiku.com/latest/api-reference/python/messaging-channels.html#dataikuapi.dss.messaging_channel.AWSSESMailMessagingChannelCreator).

## Teams and Slack

```bash
mkdir -p definitions/messaging_channels
cp -n examples/messaging_channels/example-teams.json definitions/messaging_channels/teams-notifications.json
cp -n examples/messaging_channels/example-slack.json definitions/messaging_channels/slack-notifications.json
# Edit channel_id and other local settings before creating.
python3 dss_configure.py --add-messaging-channel teams-notifications --pass
python3 dss_configure.py --add-messaging-channel slack-notifications --pass
```

Teams uses `channel_type: "msft-teams"` and `webhookType: "WORKFLOWS"`. Slack uses `channel_type: "slack"` and `mode: "WEBHOOK"`. Both examples have an empty `webhookUrl`; `--pass` prompts for the full webhook URL with hidden input. Slack API-token mode and other channel types are not supported in this first implementation.

## Credentials

The same flags work for SMTP, SES, Teams, and Slack:

| Invocation | Credential handling |
|---|---|
| No credential flag | Use `channel_configuration` exactly as supplied, including missing/empty credentials. |
| `--pass` | Hidden prompt, local DSS encryption, and atomic JSON save before creation. |
| `--get-pass ENV_VARIABLE` | Read the credential from a nonempty exported variable, then encrypt/save it before creation. Pass the variable name, not its value. |

For example, using Bash:

```bash
read -rsp 'SMTP password: ' DSS_SMTP_PASSWORD; echo
export DSS_SMTP_PASSWORD
python3 dss_configure.py --add-messaging-channel corporate-smtp --get-pass DSS_SMTP_PASSWORD
unset DSS_SMTP_PASSWORD
```

For Teams/Slack, use the same method with a variable containing the full webhook URL. The two credential flags are mutually exclusive. After checking API access and refusing an existing ID, both flags invoke `${data_dir}/bin/dku encrypt-password` and atomically save only the returned ciphertext into the selected JSON with `0600` permissions:

- SMTP: `channel_configuration.password`
- SES: `channel_configuration.secretKey`
- Teams and Slack: `channel_configuration.webhookUrl`

The encrypted value is also passed to `create_messaging_channel`, just as encrypted passwords are passed when creating connections. Neither plaintext nor ciphertext is printed or logged. As with connections and the native utility, plaintext is briefly passed as a process argument to the local `dku` encryption command. Encryption output is captured without logging.

Existing unrelated JSON fields are preserved. Concurrent edits detected during encryption abort saving and creation. A missing/empty environment variable, cancelled/empty prompt, encryption failure, or save failure prevents creation. If the JSON save succeeds but creation later fails, the encrypted value remains available for an explicit retry. No plaintext recovery copy is written.

Without a credential flag the JSON is used as supplied, including existing ciphertext, plaintext, or missing/empty credentials; the file is not rewritten. Ciphertext belongs to the DSS instance that encrypted it. For another instance, supply the original credential again through `--pass` or `--get-pass` on that instance rather than assuming the encrypted value is portable. Shared examples contain no real credentials. No shell/environment expansion occurs inside JSON strings.

Webhook ciphertext acceptance/delivery still needs verification on your DSS release; offline tests verify encryption/save and API payloads, not server-side decryption or delivery.

## API behavior

The JSON has three top-level fields, matching the API keyword arguments:

```json
{
  "channel_type": "smtp",
  "channel_id": "corporate-smtp",
  "channel_configuration": {
    "host": "smtp.example.com",
    "port": 587,
    "sender": "dataiku@example.com",
    "authorizedDomain": "example.com",
    "useCurrentUserAsSender": false,
    "useSSL": false,
    "useTLS": true,
    "login": "dataiku-service",
    "password": ""
  }
}
```

The command validates the definition before runtime bootstrap/key creation, then uses the existing temporary admin-key lifecycle. It lists channels successfully before deciding an ID is absent, calls `client.create_messaging_channel(...)` once, and reads back the ID, type, and supplied noncredential settings. It does not edit DSS configuration files directly. API listing/authentication failures are never interpreted as an absent channel.

Creation/read-back errors return nonzero and attempt temporary-key cleanup. A failed request may already have created the channel; inspect Notifications & Integrations before retrying. No automatic retry, rollback, modify/delete operation, permission update, notification hookup, or test message is performed. Permissions use the API default (all users can use the channel); permission configuration is outside this feature. Successful output/logs include only status, channel ID, and type. Raw JSON, credentials, and server exception bodies are not recorded.

Creation/read-back verifies DSS configuration, not SMTP/SES delivery or webhook connectivity. Test delivery separately in the GUI. Tests use fake clients; no live DSS channel or message was created during development.

API references: [DSS channel creation](https://developer.dataiku.com/latest/api-reference/python/client.html#dataikuapi.DSSClient.create_messaging_channel), [messaging channel handles](https://developer.dataiku.com/latest/api-reference/python/messaging-channels.html).
