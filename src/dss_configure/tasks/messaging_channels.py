"""Create SMTP, SES, Teams, and Slack messaging channels; never modify/delete or send a message."""
from copy import deepcopy
import getpass
import warnings

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.definitions import read_definition


CREDENTIAL_FIELDS = {'smtp': 'password', 'aws-ses-mail': 'secretKey', 'msft-teams': 'webhookUrl', 'slack': 'webhookUrl'}


def load_channel(selector, root):
    body = read_definition(selector, root)
    if not isinstance(body, dict) or set(body) - {'channel_type', 'channel_id', 'channel_configuration'}:
        raise ConfigureError('Messaging definition must be one object containing channel_type, channel_id, and channel_configuration only.')
    if not isinstance(body.get('channel_type'), str) or body['channel_type'] not in CREDENTIAL_FIELDS:
        raise ConfigureError('Messaging channel_type must be smtp, aws-ses-mail, msft-teams, or slack.')
    if not isinstance(body.get('channel_id'), str) or not body['channel_id'].strip():
        raise ConfigureError('Messaging definition requires a nonempty channel_id.')
    settings = body.get('channel_configuration')
    if not isinstance(settings, dict):
        raise ConfigureError('Messaging definition requires a channel_configuration object.')
    if body['channel_type'] == 'aws-ses-mail':
        for field in ('accessKey', 'regionOrEndpoint'):
            if not isinstance(settings.get(field), str) or not settings[field].strip():
                raise ConfigureError('SES configuration requires a nonempty ' + field + ' string.')
        if 'secretKey' in settings and not isinstance(settings['secretKey'], str):
            raise ConfigureError('SES secretKey must be a string when supplied.')
        if 'useCurrentUserAsSender' in settings and type(settings['useCurrentUserAsSender']) is not bool:
            raise ConfigureError('SES useCurrentUserAsSender must be a boolean.')
        for field in ('sender', 'authorizedDomain'):
            if field in settings and not isinstance(settings[field], str):
                raise ConfigureError('SES ' + field + ' must be a string when supplied.')
        return body
    if body['channel_type'] != 'smtp':
        if 'useProxy' in settings and type(settings['useProxy']) is not bool:
            raise ConfigureError('Messaging useProxy must be a boolean.')
        if 'webhookUrl' in settings and not isinstance(settings['webhookUrl'], str):
            raise ConfigureError('Messaging webhookUrl must be a string when supplied.')
        if body['channel_type'] == 'slack' and settings.get('mode') != 'WEBHOOK':
            raise ConfigureError('Slack configuration currently supports mode WEBHOOK only.')
        if body['channel_type'] == 'msft-teams' and settings.get('webhookType') not in ('WORKFLOWS', 'OFFICE365'):
            raise ConfigureError('Teams webhookType must be WORKFLOWS or OFFICE365.')
        return body
    if not isinstance(settings.get('host'), str) or not settings['host'].strip():
        raise ConfigureError('SMTP configuration requires a nonempty host.')
    if type(settings.get('port')) is not int or not 1 <= settings['port'] <= 65535:
        raise ConfigureError('SMTP port must be an integer from 1 to 65535.')
    for field in ('useCurrentUserAsSender', 'useSSL', 'useTLS'):
        if field in settings and type(settings[field]) is not bool:
            raise ConfigureError('SMTP ' + field + ' must be a boolean.')
    for field in ('sender', 'authorizedDomain', 'login', 'password'):
        if field in settings and not isinstance(settings[field], str):
            raise ConfigureError('SMTP ' + field + ' must be a string when supplied.')
    return body


def prompt_channel_credential(channel_type):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            labels = {'smtp': 'SMTP password: ', 'aws-ses-mail': 'AWS SES secret key: ', 'msft-teams': 'Teams webhook URL: ', 'slack': 'Slack webhook URL: '}
            value = getpass.getpass(labels[channel_type])
    except (EOFError, getpass.GetPassWarning):
        raise ConfigureError('--pass requires a terminal capable of hidden password entry.') from None
    if not value:
        raise ConfigureError('No messaging credential entered; no channel created.')
    return value


def add_channel(client, body, password_provider=None):
    channel_id = body['channel_id']
    # Listing failure propagates and never means the channel is absent.
    if any(item.id == channel_id for item in client.list_messaging_channels()):
        raise ConfigureError('Messaging channel already exists; no changes made.')
    credential_field = CREDENTIAL_FIELDS[body['channel_type']]
    settings = deepcopy(body['channel_configuration'])
    if password_provider:
        settings[credential_field] = password_provider()
    try:
        client.create_messaging_channel(channel_type=body['channel_type'], channel_id=channel_id,
                                        channel_configuration=settings)
    except Exception:
        raise ConfigureError('Messaging channel creation failed. Inspect DSS before retrying: the server may have accepted the request. Nothing was automatically modified or deleted.') from None
    try:
        channel = client.get_messaging_channel(channel_id)
        if channel.id != channel_id or channel.type != body['channel_type']:
            raise ValueError()
        saved = channel.get_settings().get_raw()
        if any(saved.get(field) != value for field, value in settings.items() if field not in set(CREDENTIAL_FIELDS.values()) | {'authorizationToken', 'accessKey'}):
            raise ValueError()
    except Exception:
        raise ConfigureError('Messaging channel creation returned successfully, but read-back verification failed. Inspect DSS before retrying; the channel was not deleted.') from None
    return {'status': 'created', 'channel_id': channel_id, 'type': body['channel_type']}
