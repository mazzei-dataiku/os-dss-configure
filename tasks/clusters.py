"""Register existing EKS cluster definitions; never install, start, or attach."""
from copy import deepcopy
import json
from pathlib import Path
import re

from lib.config import ConfigureError
from lib.settings import contains

EKS_ATTACH_TYPE = 'pycluster_eks-clusters_attach-eks-cluster'
CREATE_FIELDS = {'name', 'type', 'architecture', 'params'}


def cluster_path(selector, root):
    if not re.fullmatch(r'(?:local/)?[A-Za-z0-9][A-Za-z0-9_.-]*', selector):
        raise ConfigureError('Choose a cluster definition name, optionally prefixed with local/.')
    root = Path(root).resolve()
    name = selector if selector.endswith('.json') else selector + '.json'
    path = (root / name).resolve()
    if root not in path.parents:
        raise ConfigureError('Cluster definition must stay under definitions/clusters/.')
    return path


def load_cluster(selector, root):
    try:
        body = json.loads(cluster_path(selector, root).read_text())
    except (OSError, ValueError):
        raise ConfigureError('Cannot read cluster definition JSON under definitions/clusters/.') from None
    if not isinstance(body, dict) or set(body) - CREATE_FIELDS:
        raise ConfigureError('Cluster definition must be one object containing only name, type, architecture, and params. Generated IDs and exported runtime metadata are not create parameters.')
    if not isinstance(body.get('name'), str) or not body['name'].strip():
        raise ConfigureError('Cluster definition requires a nonempty DSS display name.')
    if body.get('type') != EKS_ATTACH_TYPE:
        raise ConfigureError('Only existing-EKS attachment definitions are supported by --add-cluster.')
    if body.get('architecture') != 'KUBERNETES':
        raise ConfigureError('Cluster architecture must be KUBERNETES.')
    params = body.get('params')
    config = params.get('config') if isinstance(params, dict) else None
    if not isinstance(config, dict) or not isinstance(config.get('clusterId'), str) or not config['clusterId'].strip():
        raise ConfigureError('Cluster definition requires params.config.clusterId: the existing AWS EKS cluster name.')
    connection = config.get('connectionInfo', {})
    if not isinstance(connection, dict):
        raise ConfigureError('params.config.connectionInfo must be an object.')
    if connection.get('mode') == 'INLINE':
        inline = connection.get('inlinedConfig')
        if not isinstance(inline, dict) or not isinstance(inline.get('region'), str) or not inline['region'].strip():
            raise ConfigureError('INLINE EKS connection settings require a nonempty inlinedConfig.region.')
    return body


def add_cluster(client, body):
    # List calls must succeed; permission/network errors are never absence.
    plugins = client.list_plugins()
    if not isinstance(plugins, list) or any(not isinstance(p, dict) or not isinstance(p.get('id'), str) for p in plugins):
        raise ConfigureError('DSS returned an unexpected plugin list; no cluster registered.')
    if not any(p['id'] == 'eks-clusters' for p in plugins):
        raise ConfigureError('The eks-clusters plugin must already be installed. No installation was attempted.')
    existing = client.list_clusters()
    if not isinstance(existing, list) or any(not isinstance(item, dict) or not (item.get('id') or item.get('name')) for item in existing):
        raise ConfigureError('DSS returned an unexpected cluster list; no cluster registered.')
    if any(body['name'] in (item.get('name'), item.get('id')) for item in existing):
        raise ConfigureError('A DSS cluster with this name or ID already exists; no changes made.')
    try:
        cluster = client.create_cluster(cluster_name=body['name'], cluster_type=body['type'],
                                        params=deepcopy(body['params']), cluster_architecture=body['architecture'])
    except Exception:
        raise ConfigureError('Cluster registration failed or is uncertain. Inspect DSS before retrying: the server may have accepted the request. No automatic retry, modification, deletion, or Start/Attach was attempted.') from None
    try:
        cluster_id = cluster.cluster_id
        if not isinstance(cluster_id, str) or not cluster_id:
            raise ValueError()
        saved = cluster.get_settings().get_raw()
        if not contains(saved, body):
            raise ValueError()
    except Exception:
        raise ConfigureError('Cluster registration returned successfully, but settings read-back failed or differed. Inspect Administration > Clusters before retrying. The definition was not deleted and Start/Attach was not called.') from None
    return {'status': 'registered', 'cluster_id': cluster_id, 'name': body['name'],
            'type': body['type'], 'architecture': body['architecture'],
            'start_attach_performed': False}
