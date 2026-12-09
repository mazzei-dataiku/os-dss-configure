"""Create connections from JSON; never modify or delete existing connections."""
import json
import os
import re
from pathlib import Path

from lib.config import ConfigureError


CREATE_FIELDS = {'name', 'type', 'params', 'usableBy', 'allowedGroups', 'description'}


def resolve_values(value):
    if isinstance(value, dict):
        return {key: resolve_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_values(item) for item in value]
    if isinstance(value, str):
        match = re.fullmatch(r'\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}', value)
        if match:
            resolved = os.environ.get(match[1])
            if not resolved:
                raise ConfigureError('A required connection credential/environment variable is missing or empty: ' + match[1])
            return resolved
        if value.startswith('e:AES:') or value in ('__REDACTED__', '[REDACTED]'):
            raise ConfigureError('Replace exported encrypted/redacted values with destination credentials or ${env:VARIABLE} references.')
    return value


def load_connection(selector, root):
    # Named files under definitions/connections, optionally in its ignored local/ directory.
    if not re.fullmatch(r'(?:local/)?[A-Za-z0-9][A-Za-z0-9_.-]*', selector):
        raise ConfigureError('Choose a definition name, optionally prefixed with local/.')
    name = selector if selector.endswith('.json') else selector + '.json'
    root = Path(root).resolve()
    path = (root / name).resolve()
    if root not in path.parents:
        raise ConfigureError('Connection definition must stay under definitions/connections/.')
    try:
        body = json.loads(path.read_text())
    except (OSError, ValueError):
        raise ConfigureError('Cannot read connection definition JSON under definitions/connections/.') from None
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
    return resolve_values(body)


def add_connection(client, body):
    name = body['name']
    # An authentication/network error propagates; it is never treated as absence.
    if name in client.list_connections():
        raise ConfigureError('Connection already exists; no changes made.')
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
