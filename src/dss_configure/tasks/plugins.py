"""Ensure listed store plugins and their managed code envs are installed."""
from copy import deepcopy
import json
from pathlib import Path
import re

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.definitions import read_definition
from dss_configure.lib.settings import private_backup


def load_install_list(root):
    items = read_definition('install_list', root)
    if not isinstance(items, list) or any(not isinstance(item, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}', item) for item in items):
        raise ConfigureError('Plugin install_list.json must be an array of plugin IDs, such as ["agent-hub", "eks-clusters"].')
    return list(dict.fromkeys(items))


def installed_plugins(client):
    items = client.list_plugins()
    if not isinstance(items, list) or any(not isinstance(item, dict) or not isinstance(item.get('id'), str) for item in items):
        raise ConfigureError('DSS returned an invalid installed-plugin list; no installation attempted for this item.')
    return {item['id']: item for item in items}


def code_env_spec(config, plugin_id, item, install_result):
    """Inspect declared local options, with API metadata as a fallback."""
    desc = install_result.get('pluginDesc', {}) if isinstance(install_result, dict) else {}
    api_spec = None
    for metadata in (desc, item):
        if isinstance(metadata, dict) and 'codeEnvSpec' in metadata:
            spec = metadata['codeEnvSpec']
            if spec is None:
                continue
            if not isinstance(spec, dict):
                raise ConfigureError('Unexpected plugin code-environment metadata; inspect the plugin in DSS.')
            api_spec = spec
            break
    location = 'dev' if item.get('isDev') else 'installed'
    plugin_root = config.data_dir / 'plugins' / location / plugin_id
    try:
        if not plugin_root.is_dir():
            if api_spec is not None:
                return api_spec
            raise ConfigureError('Cannot inspect installed plugin code-environment requirements under data_dir/plugins. Check data_dir and plugin files in DSS.')
        environments = [plugin_root / 'code-env' / language for language in ('python', 'R')
                        if (plugin_root / 'code-env' / language).is_dir()]
        if not environments:
            return api_spec
        if len(environments) != 1:
            raise ConfigureError('Plugin declares more than one managed environment; review it in DSS before proceeding.')
        descriptor = environments[0] / 'desc.json'
        if not descriptor.exists():
            return api_spec if api_spec is not None else {}
        spec = json.loads(descriptor.read_text())
        if not isinstance(spec, dict):
            raise ValueError()
        return spec
    except (OSError, ValueError):
        raise ConfigureError('Cannot read the local plugin code-environment descriptor. Inspect plugin files/permissions; descriptor contents were not logged.') from None


def wait_for_task(future, log, plugin_id, stage):
    job_id = getattr(future, 'job_id', None)
    if isinstance(job_id, str):
        log.record('plugin_task_started', plugin_id=plugin_id, stage=stage, job_id=job_id)
    return future.wait_for_result()


def check_future_result(result):
    if isinstance(result, dict) and isinstance(result.get('messages'), dict) and result['messages'].get('error'):
        raise ConfigureError('DSS reported errors in the asynchronous operation result. Inspect its task details in the Plugins GUI.')


def failure_reason(error, stage):
    # Keep provider/pip output out of logs: it can contain authenticated URLs.
    status = getattr(getattr(error, 'response', None), 'status_code', None)
    reason = {'error_type': type(error).__name__, 'reason': 'The operation failed or its outcome is uncertain. Inspect Plugins and its task/code-environment logs before retrying.'}
    if isinstance(error, ConfigureError):
        reason['reason'] = str(error)
    if type(status) is int:
        reason['http_status'] = status
    text = (type(error).__name__ + ': ' + str(error))[:20000].lower()
    if not isinstance(error, ConfigureError):
        if 'certificate verify failed' in text or 'certificate_verify_failed' in text:
            reason['reason'] = 'TLS validation failed. Check trust settings for the plugin store/package repositories.'
        elif 'no matching distribution found' in text or 'could not find a version that satisfies' in text:
            reason['reason'] = 'A required package/version could not be resolved. Check the plugin Python requirements and package repository access.'
        elif 'interpreter' in text and any(word in text for word in ('not found', 'missing', 'not available', 'unsupported')):
            reason['reason'] = 'The required interpreter is unavailable. Install the supported Python/R version or review the plugin environment in DSS.'
        elif status in (401, 403):
            reason['reason'] = 'Access was denied. Check DSS permissions and store/repository access.'
    reason['stage'] = stage
    return reason


def install_plugins(client, config, ids, log):
    # Fail globally on the initial API access check, rather than claiming absence.
    installed_plugins(client)
    results = []
    for plugin_id in ids:
        stage = 'plugin lookup'
        entry = {'id': plugin_id}
        try:
            item = installed_plugins(client).get(plugin_id)
            install_result = None
            entry['installation'] = 'already_installed' if item is not None else 'not_confirmed'
            if item is None:
                stage = 'plugin installation'
                log.record('plugin_step', plugin_id=plugin_id, stage=stage)
                install_result = wait_for_task(client.install_plugin_from_store(plugin_id), log, plugin_id, stage)
                check_future_result(install_result)
                item = installed_plugins(client).get(plugin_id)
                if item is None:
                    raise ConfigureError('Plugin installation completed but the plugin was absent during read-back. Inspect DSS before retrying.')
                entry['installation'] = 'installed'
            plugin = client.get_plugin(plugin_id)
            stage = 'code environment inspection'
            log.record('plugin_step', plugin_id=plugin_id, stage=stage)
            settings = plugin.get_settings().get_raw()
            existing_env = settings.get('codeEnvName')
            if existing_env is not None and not isinstance(existing_env, str):
                raise ConfigureError('Plugin has an invalid code-environment assignment; inspect it in DSS.')
            if existing_env:
                entry['code_environment'] = {'status': 'already_configured', 'name': existing_env}
            else:
                spec = code_env_spec(config, plugin_id, item, install_result)
                if spec is None:
                    entry['code_environment'] = {'status': 'not_required'}
                else:
                    conda = spec.get('conda', False)
                    if type(conda) is not bool:
                        raise ConfigureError('Plugin conda setting is not a boolean; inspect its environment descriptor.')
                    stage = 'code environment creation'
                    log.record('plugin_step', plugin_id=plugin_id, stage=stage)
                    creation = wait_for_task(plugin.create_code_env(conda=conda), log, plugin_id, stage)
                    check_future_result(creation)
                    env_name = creation.get('envName') if isinstance(creation, dict) else None
                    if not isinstance(env_name, str) or not env_name:
                        raise ConfigureError('Code environment creation returned no environment name. Inspect DSS before retrying; an unassigned environment may exist.')
                    entry['created_code_environment'] = env_name
                    stage = 'code environment assignment'
                    fresh = plugin.get_settings()
                    current = deepcopy(fresh.get_raw())
                    bound = current.get('codeEnvName')
                    if bound and bound != env_name:
                        raise ConfigureError('The plugin acquired another code-environment assignment during setup. That assignment was preserved; the newly created environment was not deleted.')
                    if not bound:
                        backup = private_backup(config, 'plugin-' + plugin_id, current)
                        entry['settings_backup'] = backup
                        fresh.set_code_env(env_name)
                        fresh.save()
                    if plugin.get_settings().get_raw().get('codeEnvName') != env_name:
                        raise ConfigureError('Code-environment assignment read-back failed. Inspect DSS before retrying; no automatic rollback was performed.')
                    entry['code_environment'] = {'status': 'created', 'name': env_name}
            entry['status'] = 'ready'
            log.record('plugin_ready', **entry)
        except Exception as error:
            entry['status'] = 'failed'
            entry['diagnostic'] = failure_reason(error, stage)
            log.failure(error, 'plugin ' + plugin_id + ': ' + stage)
            log.record('plugin_failure', **entry)
        results.append(entry)
    failed = sum(item['status'] == 'failed' for item in results)
    return {'status': 'completed_with_errors' if failed else 'completed', 'failed': failed, 'plugins': results}
