"""Create connections from JSON; never modify or delete existing connections."""

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.definitions import definition_file, read_definition


CREATE_FIELDS = {'name', 'type', 'params', 'usableBy', 'allowedGroups', 'description'}


def connection_path(selector, root):
    return definition_file(selector, root)

def load_connection(selector, root):
    body = read_definition(selector, root)
    if not isinstance(body, dict):
        raise ConfigureError('Connection definition must be one JSON object, not the entire connections.json file.')
    body.pop('creationTag', None)  # instance-generated metadata is not a create parameter
    if set(body) - CREATE_FIELDS:
        raise ConfigureError('Definition has unsupported top-level fields. Keep name, type, params, usableBy, allowedGroups, and description; other exported settings need separate future support.')
    if not isinstance(body.get('name'), str) or not body['name'].strip():
        raise ConfigureError('Connection definition requires a nonempty name.')
    if not isinstance(body.get('type'), str) or not body['type'].strip():
        raise ConfigureError('Connection definition requires a nonempty type.')
    if not isinstance(body.get('params'), dict):
        raise ConfigureError('Connection definition requires a params object.')
    if body.get('usableBy', 'ALL') not in ('ALL', 'ALLOWED'):
        raise ConfigureError('usableBy must be ALL or ALLOWED.')
    groups = body.get('allowedGroups', [])
    if not isinstance(groups, list) or any(not isinstance(g, str) or not g.strip() for g in groups):
        raise ConfigureError('allowedGroups must be a list of group names.')
    if body.get('description') is not None and not isinstance(body['description'], str):
        raise ConfigureError('description must be a string.')
    return body


def add_connection(client, body, prepare=None):
    name = body['name']
    # An authentication/network error propagates; it is never treated as absence.
    if name in client.list_connections():
        raise ConfigureError('Connection already exists; no changes made.')
    if prepare:
        prepare()
    try:
        client.create_connection(name=name, type=body['type'], params=body['params'],
                                 usable_by=body.get('usableBy', 'ALL'),
                                 allowed_groups=body.get('allowedGroups', []), description=body.get('description'))
    except Exception:
        raise ConfigureError('Connection creation failed. Inspect DSS before retrying: the server may have accepted the request. Nothing was automatically modified or deleted.') from None
    try:
        saved = client.get_connection(name).get_settings().get_raw()
        if saved.get('type') != body['type']:
            raise ValueError()
    except Exception:
        raise ConfigureError('Connection creation returned successfully, but read-back verification failed. Inspect DSS before retrying; the connection was not deleted.') from None
    return {'status': 'created', 'connection': name, 'type': body['type']}
