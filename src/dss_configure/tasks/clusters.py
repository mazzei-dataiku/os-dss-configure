"""Register existing EKS definitions and explicitly attempt guarded attachment."""
from copy import deepcopy

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.definitions import definition_file, read_definition
from dss_configure.lib.settings import contains

EKS_ATTACH_TYPE = 'pycluster_eks-clusters_attach-eks-cluster'
CREATE_FIELDS = {'name', 'type', 'architecture', 'params'}


def cluster_path(selector, root):
    return definition_file(selector, root)

def load_cluster(selector, root):
    body = read_definition(selector, root)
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


class ClusterNotFound(ConfigureError):
    """The requested cluster is absent from the DSS registry."""


def find_cluster(client, selector, *, id_only=False):
    existing = client.list_clusters()
    if not isinstance(existing, list) or any(not isinstance(item, dict) or not (item.get('id') or item.get('name')) for item in existing):
        raise ConfigureError('DSS returned an unexpected cluster list.')
    matches = [item for item in existing if selector == item.get('id')
               or (not id_only and selector == item.get('name'))]
    if len(matches) > 1:
        raise ConfigureError('More than one registered DSS cluster matches; use the exact DSS cluster ID.')
    return matches[0] if matches else None


def registered_cluster_id(item):
    cluster_id = item.get('id') or item.get('name')
    if not isinstance(cluster_id, str) or not cluster_id:
        raise ConfigureError('The matching DSS cluster has no usable ID.')
    return cluster_id


def add_cluster(client, body):
    # List calls must succeed; permission/network errors are never absence.
    existing = find_cluster(client, body['name'])
    if existing is not None:
        cluster_id = registered_cluster_id(existing)
        state = client.get_cluster(cluster_id).get_status().get_raw().get('state') or 'UNKNOWN'
        state_label = 'STOPPED' if state == 'NONE' else state
        return {'status': 'already_exists', 'cluster_id': cluster_id,
                'name': existing.get('name') or body['name'],
                'state': state, 'message': f'Cluster already exists. Current state is {state_label}.',
                'start_attach_performed': False}

    plugins = client.list_plugins()
    if not isinstance(plugins, list) or any(not isinstance(p, dict) or not isinstance(p.get('id'), str) for p in plugins):
        raise ConfigureError('DSS returned an unexpected plugin list; no cluster registered.')
    if not any(p['id'] == 'eks-clusters' for p in plugins):
        raise ConfigureError('The eks-clusters plugin must already be installed. No installation was attempted.')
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


def cluster_id_from_definition(client, body):
    return resolve_cluster_id(client, body['name'])


def resolve_cluster_id(client, selector, *, id_only=False):
    item = find_cluster(client, selector, id_only=id_only)
    if item is None:
        raise ClusterNotFound('Cluster does not exist in DSS.')
    return registered_cluster_id(item)


def attach_cluster(client, cluster_id, log, timeout=60):
    """Try one Start/Attach on a registered existing-EKS definition only."""
    import re
    from dss_configure.lib.client import bounded_requests
    from dss_configure.lib.cluster_diagnostics import diagnose

    if not isinstance(cluster_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}', cluster_id):
        raise ConfigureError('Use the exact registered DSS cluster_id, not a filename, path, or AWS ARN.')
    stage = 'preflight'
    attempted = False
    next_step = 'Review Administration > Clusters in DSS and check the operation state before retrying. If needed, correct the registered cluster settings there, then explicitly retry --attach-cluster with the same definition name or DSS ID. Current GUI settings will be used; local JSON is not reapplied.'
    def warning(status, code, reason, **extra):
        details = {'code': code, 'reason': reason, **extra}
        log.record('cluster_attach_warning', cluster_id=cluster_id, stage=stage,
                   start_attach_performed=attempted, diagnostic=details, next=next_step)
        return {'status': status, 'cluster_id': cluster_id, 'start_attach_performed': attempted,
                'warning': details, 'next': next_step}
    try:
        with bounded_requests(client, timeout):
            cluster = client.get_cluster(cluster_id)
            state = cluster.get_status().get_raw().get('state')
            log.record('cluster_attach_preflight', cluster_id=cluster_id,
                       state=state if state in ('NONE', 'STARTING', 'RUNNING', 'STOPPING') else 'UNRECOGNIZED')
            if state == 'RUNNING':
                return {'status': 'already_running', 'cluster_id': cluster_id,
                        'start_attach_performed': False, 'state': state}
            settings = cluster.get_settings().get_raw()
            if settings.get('type') != EKS_ATTACH_TYPE or settings.get('architecture') != 'KUBERNETES':
                return warning('attach_not_attempted', 'unsupported_cluster_type',
                               'Start/Attach is restricted to existing-EKS attachment definitions with KUBERNETES architecture; no operation was sent.')
            if state != 'NONE':
                return warning('attach_not_attempted', 'cluster_state_not_ready',
                               'The cluster is transitioning or has an unrecognized state. Inspect DSS before trying Start/Attach; no operation was sent.')
            stage = 'start_attach'
            log.record('cluster_attach_attempt', cluster_id=cluster_id, request_timeout_seconds=timeout)
            # Mark uncertain once the request could be sent. Never retry it.
            attempted = True
            cluster.start()
            stage = 'verification'
            state = cluster.get_status().get_raw().get('state')
            if state == 'RUNNING':
                log.record('cluster_attached', cluster_id=cluster_id, state=state)
                return {'status': 'attached', 'cluster_id': cluster_id,
                        'start_attach_performed': True, 'state': state}
            if state == 'STARTING':
                return warning('attach_in_progress', 'verification_pending',
                               'DSS reports STARTING. The request was accepted, but attachment is not confirmed yet. Inspect DSS; no polling or retry was performed.')
            return warning('attach_uncertain', 'running_state_not_confirmed',
                           'DSS did not report RUNNING after Start/Attach. Inspect the cluster operation details and configuration in DSS before retrying.')
    except ConfigureError:
        raise
    except KeyboardInterrupt as error:
        log.failure(error, 'cluster attachment ' + stage)
        return warning('attach_uncertain' if attempted else 'attach_not_attempted', 'interrupted',
                       'The client was interrupted. A submitted attach may still be running; inspect DSS before trying again.')
    except Exception as error:
        diagnostic = diagnose(error)
        log.failure(error, 'cluster attachment ' + stage)
        uncertain = attempted and (stage == 'verification' or diagnostic['code'] in ('timeout', 'network_connection', 'unclassified_error') or diagnostic.get('http_status', 0) >= 500)
        return warning('attach_uncertain' if uncertain else 'attach_failed' if attempted else 'attach_not_attempted', **diagnostic)


def register_and_attach(client, body, log, timeout=60):
    """Successful registration survives attachment warnings and GUI corrections."""
    result = add_cluster(client, body)
    if result['status'] == 'already_exists':
        log.record('cluster_already_exists', **result)
        return result
    log.record('cluster_registered', **result)
    try:
        attachment = attach_cluster(client, result['cluster_id'], log, timeout=timeout)
    except Exception as error:
        from dss_configure.lib.cluster_diagnostics import diagnose
        diagnostic = ({'code': 'attachment_preparation_failed', 'reason': str(error), 'error_type': type(error).__name__}
                      if isinstance(error, ConfigureError) else diagnose(error))
        log.failure(error, 'attachment after cluster registration')
        attachment = {'status': 'attach_not_attempted' if isinstance(error, ConfigureError) else 'attach_uncertain',
                      'cluster_id': result['cluster_id'],
                      'start_attach_performed': False if isinstance(error, ConfigureError) else None,
                      'warning': diagnostic,
                      'next': 'Registration succeeded. Inspect Administration > Clusters and the operation state. Correct settings in the GUI if needed, then retry --attach-cluster with the same definition name or registered DSS ID.'}
        log.record('cluster_attach_warning', stage='attachment after registration', **attachment)
    result['start_attach_performed'] = attachment['start_attach_performed']
    result['attachment'] = attachment
    if 'warning' in attachment:
        result['warning'] = attachment['warning']
        result['next'] = attachment['next']
    return result
