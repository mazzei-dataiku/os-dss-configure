# Messaging channel definitions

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

The same flags work for all three examples:

| Invocation | Credential handling |
|---|---|
| No credential flag | Use `channel_configuration` exactly as supplied, including missing/empty credentials. |
| `--pass` | Hidden terminal prompt: SMTP password, Teams webhook URL, or Slack webhook URL. |
| `--get-pass ENV_VARIABLE` | Read that credential from a nonempty exported environment variable. Pass its name, not its value. |

For example, using Bash:

```bash
read -rsp 'SMTP password: ' DSS_SMTP_PASSWORD; echo
export DSS_SMTP_PASSWORD
python3 dss_configure.py --add-messaging-channel corporate-smtp --get-pass DSS_SMTP_PASSWORD
unset DSS_SMTP_PASSWORD
```

For Teams/Slack, use the same method with a variable containing the full webhook URL. The two credential flags are mutually exclusive. For messaging channels, prompted/environment credentials override only `password` (SMTP) or `webhookUrl` (Teams/Slack) in memory for creation. They are **not written back to JSON**, encrypted locally, printed, or logged. This differs from the connection task, where those flags encrypt and save `params.password`. Customer credentials placed directly in a private JSON file are passed as supplied; keep file permissions restricted. Shared examples contain no real credentials. No shell/environment expansion occurs inside JSON strings.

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

Creation/read-back verifies DSS configuration, not SMTP delivery or webhook connectivity. Test delivery separately in the GUI. Tests use fake clients; no live DSS channel or message was created during development.

API references: [DSS channel creation](https://developer.dataiku.com/latest/api-reference/python/client.html#dataikuapi.DSSClient.create_messaging_channel), [messaging channel handles](https://developer.dataiku.com/latest/api-reference/python/messaging-channels.html).
