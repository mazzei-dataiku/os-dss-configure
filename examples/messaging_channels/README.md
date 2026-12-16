# Messaging Channel Definitions

Use this guide to create DSS messaging channels from local JSON files.

## Prepare Files

```bash
python3 dss_configure.py --enable messaging-channels
```

This copies missing SMTP, SES, Teams, and Slack templates into `definitions/messaging_channels/` and preserves existing local files.

Manual equivalent:

```bash
mkdir -p definitions/messaging_channels
cp -n examples/messaging_channels/example-smtp.json definitions/messaging_channels/corporate-smtp.json
cp -n examples/messaging_channels/example-ses.json definitions/messaging_channels/corporate-ses.json
cp -n examples/messaging_channels/example-teams.json definitions/messaging_channels/teams-notifications.json
cp -n examples/messaging_channels/example-slack.json definitions/messaging_channels/slack-notifications.json
```

## Edit

Edit only the channel definitions you plan to create:

```bash
vi definitions/messaging_channels/corporate-smtp.json
```

Review these values:

| Field | Purpose |
|---|---|
| `channel_id` | DSS channel ID to create. |
| `channel_type` | One of `smtp`, `aws-ses-mail`, `msft-teams`, or `slack`. |
| `channel_configuration` | Channel-specific host, sender, region, webhook, or provider settings. |

Credential field by channel type:

| Channel type | Credential field |
|---|---|
| `smtp` | `channel_configuration.password` |
| `aws-ses-mail` | `channel_configuration.secretKey` |
| `msft-teams` | `channel_configuration.webhookUrl` |
| `slack` | `channel_configuration.webhookUrl` |

## Apply

Create the selected channel as the DSS Linux account:

```bash
python3 dss_configure.py --add-messaging-channel corporate-smtp --pass
```

Use `--pass` to prompt for the credential, encrypt it with local DSS, save it into the local JSON, and then create the channel. Use `--get-pass ENV_VARIABLE` instead when automation should read the secret from an exported environment variable.

## Behavior

- The command reads `definitions/messaging_channels/<name>.json`.
- It creates a new messaging channel through the DSS API.
- It does not update or delete an existing channel with the same ID.
- Create only the channel files you need; `--enable` does not create DSS channels.
- Local definition files are Git-ignored and should not be committed.

## Related Files

- Templates: `examples/messaging_channels/example-*.json`
- Local definitions: `definitions/messaging_channels/`
- Detailed reference: `../../docs/DETAILED_GUIDE.md`
