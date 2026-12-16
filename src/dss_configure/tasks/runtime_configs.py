"""Merge named container/Spark settings from local JSON through the DSS API."""
from copy import deepcopy
import math
import re
from pathlib import Path

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.definitions import read_definition
from dss_configure.lib.driver_host import network_snapshot, reconcile_driver_hosts
from dss_configure.lib.hostfiles import regular_file, write_atomic
from dss_configure.lib.settings import update_section

SECTIONS = {'containers': 'containerSettings', 'spark': 'sparkSettings'}
SETTINGS_FIELDS = {
    'containers': {'defaultExecutionConfig', 'defaultExecutionConfigForVisualRecipesWorkloads', 'defaultExecutionConfigForExporters', 'defaultWebappsK8SExposition', 'defaultWebappsDockerExposition', 'executionConfigsGenericOverrides', 'cdeEnabled', 'cdePluginSupport', 'autoRebuildCDEImageOnPluginChange', 'automaticRebuildOfOutdatedContainerImages', 'maximumConcurrentImageBuilds'},
    'spark': {'sparkEnabled', 'additionalSparkSubmitJars', 'environmentVariables', 'executionConfigsGenericOverrides', 'configForJupyter', 'configForSEK', 'configForInteractive', 'useNativeProcessors', 'engineCreationSettings', 'yarnClusterSettings', 'interactiveExecutionEngine'}
}
BUILD_FIELDS = {'name', 'isFinal', 'baseImageType', 'imageBuilderType', 'dockerBuilderConfig', 'dkuInClusterBuilderConfig', 'openshiftBuilderConfig', 'properties'}
EXEC_FIELDS = {
    'containers': {'name', 'type', 'properties', 'usableBy', 'allowedGroups', 'workloadType', 'dockerRuntimeConfig', 'kubernetesRuntimeConfig', 'DKU_TMPDIR', 'isFinal', 'imageBuildConfig'},
    'spark': {'name', 'description', 'conf', 'kubernetesSettings', 'cloudCredentialsSettings', 'imageBuildConfig'}
}
DEFAULT_FIELDS = {'containers': ('defaultExecutionConfig', 'defaultExecutionConfigForVisualRecipesWorkloads', 'defaultExecutionConfigForExporters'), 'spark': ('configForJupyter', 'configForSEK', 'configForInteractive')}
KEYED_LISTS = {'conf', 'properties', 'customLimits', 'customRequests', 'namespaceLabels', 'environmentVariables', 'executionConfigsGenericOverrides'}


def _object(body, fields):
    if not isinstance(body, dict) or set(body) - fields:
        raise ConfigureError('Runtime JSON must be an object with only fields supported for its directory; do not supply the whole general-settings export.')
    return body


def _name(body):
    value = body.get('name')
    if not isinstance(value, str) or not value.strip():
        raise ConfigureError('Every runtime/build definition requires a nonempty name.')
    return value


def _json_values(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ConfigureError('Runtime JSON cannot contain NaN or infinite numbers.')
    if isinstance(value, dict):
        for item in value.values():
            _json_values(item)
    elif isinstance(value, list):
        for item in value:
            _json_values(item)


def _unique(items, field):
    if not isinstance(items, list) or any(not isinstance(item, dict) or not isinstance(item.get(field), str) or not item[field].strip() for item in items):
        raise ConfigureError('Runtime configuration lists require objects with unique nonempty ' + field + ' fields.')
    if len({item[field] for item in items}) != len(items):
        raise ConfigureError('Duplicate runtime configuration names/property keys are not allowed.')


def _validate_cloud_credentials(value):
    if not isinstance(value, dict):
        raise ConfigureError('cloudCredentialsSettings must be a JSON object.')
    if 'enabled' in value and type(value['enabled']) is not bool:
        raise ConfigureError('Managed cloud credentials enabled must be a boolean.')
    for provider in ('aws', 'azure', 'gcp'):
        if provider not in value:
            continue
        settings = value[provider]
        if not isinstance(settings, dict):
            raise ConfigureError('Managed cloud provider settings must be JSON objects.')
        if 'mode' in settings and (not isinstance(settings['mode'], str) or not settings['mode'].strip()):
            raise ConfigureError('Managed cloud credential mode must be a nonempty string.')
        if 'connections' in settings and (not isinstance(settings['connections'], list) or any(not isinstance(name, str) or not name.strip() for name in settings['connections'])):
            raise ConfigureError('Managed cloud credential connections must be a list of nonempty connection names.')
        if 'provideGlueClientCredential' in settings and type(settings['provideGlueClientCredential']) is not bool:
            raise ConfigureError('provideGlueClientCredential must be a boolean.')


def _validate_tree(value, field=''):
    if field == 'cloudCredentialsSettings':
        _validate_cloud_credentials(value)
    list_fields = {'conf', 'properties', 'customLimits', 'customRequests', 'namespaceLabels', 'allowedGroups', 'pushConfigs', 'hostPathVolumes', 'additionalSparkSubmitJars', 'environmentVariables'}
    object_fields = {'dockerBuilderConfig', 'dkuInClusterBuilderConfig', 'openshiftBuilderConfig', 'dockerRuntimeConfig', 'kubernetesRuntimeConfig', 'kubernetesSettings', 'kubernetesResources', 'cloudCredentialsSettings', 'engineCreationSettings', 'defaultWebappsK8SExposition', 'defaultWebappsDockerExposition', 'yarnClusterSettings'}
    if (field in list_fields and not isinstance(value, list)) or (field in object_fields and not isinstance(value, dict)):
        raise ConfigureError('Runtime nested setting has the wrong JSON object/list type.')
    if field in KEYED_LISTS and isinstance(value, list):
        _unique(value, 'key')
    if field in ('conf', 'properties', 'customLimits', 'customRequests') and isinstance(value, list):
        if any(not isinstance(item.get('value'), str) for item in value):
            raise ConfigureError('Runtime property values must be strings, including numeric Spark/GPU properties.')
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ('ensureNamespaceCompliance', 'createNamespace', 'managedKubernetes', 'useNativeProcessors', 'sparkEnabled', 'cdeEnabled', 'cdePluginSupport', 'autoRebuildCDEImageOnPluginChange', 'automaticRebuildOfOutdatedContainerImages', 'dockerTLSVerify', 'enableCustomSHM', 'isFinal', 'secret', 'useGlobalMetastore') and type(item) is not bool:
                raise ConfigureError('Runtime boolean setting has the wrong JSON type.')
            if key in ('nodeSelector', 'managedNamespace', 'kubernetesNamespace', 'imageBuildConfig', 'executionConfig', 'authenticationMode') and not isinstance(item, str):
                raise ConfigureError('Runtime namespace/selector/reference values must be strings; use an empty string for an unused selector.')
            if key in ('memRequestMB', 'memLimitMB') and type(item) is not int:
                raise ConfigureError('Runtime memory requests/limits must be integer MB values.')
            if key in ('memRequestMB', 'memLimitMB', 'cpuRequest', 'cpuLimit') and (type(item) not in (int, float) or (item != -1 and item < 0)):
                raise ConfigureError('Runtime resources must be nonnegative numbers or -1 for the DSS default.')
            if key == 'maximumConcurrentImageBuilds' and (type(item) is not int or item <= 0):
                raise ConfigureError('maximumConcurrentImageBuilds must be a positive integer.')
            _validate_tree(item, key)
        for request, limit in (('memRequestMB', 'memLimitMB'), ('cpuRequest', 'cpuLimit')):
            if value.get(request, -1) >= 0 and value.get(limit, -1) >= 0 and value[request] > value[limit]:
                raise ConfigureError('Runtime resource requests cannot exceed limits.')
    elif isinstance(value, list):
        for item in value:
            _validate_tree(item)


def load_runtime_definitions(domain, root):
    root = Path(root)
    if domain not in SECTIONS:
        raise ConfigureError('Unknown runtime settings domain.')
    if not root.is_dir():
        raise ConfigureError('Create definitions/' + domain + '/ from examples/' + domain + '/ first.')
    resolved_root = root.resolve()
    bundle = {'settings': {}, 'buildConfigs': [], 'executionConfigs': []}
    path = root / 'settings.json'
    if path.exists() or path.is_symlink():
        bundle['settings'] = _object(read_definition('settings', root), SETTINGS_FIELDS[domain])
    for directory, key, fields in [('build-configs', 'buildConfigs', BUILD_FIELDS), ('execution-configs', 'executionConfigs', EXEC_FIELDS[domain])]:
        folder = root / directory
        if folder.is_symlink() and resolved_root not in folder.resolve().parents:
            raise ConfigureError('Runtime definition folders must stay within their domain directory.')
        if folder.exists() and not folder.is_dir():
            raise ConfigureError('Expected a runtime definitions directory.')
        for path in sorted(folder.glob('*.json')):
            body = _object(read_definition(path.name, folder), fields)
            _name(body)
            bundle[key].append(body)
        _unique(bundle[key], 'name')
    if not any(bundle.values()):
        raise ConfigureError('No runtime settings or named definitions found; copy and edit the examples first.')
    _json_values(bundle)
    _validate_tree(bundle)
    overrides = bundle['settings'].get('executionConfigsGenericOverrides')
    if overrides is not None and not isinstance(overrides, dict if domain == 'containers' else list):
        raise ConfigureError('Generic execution overrides must match the domain object/list structure.')
    for key in DEFAULT_FIELDS[domain]:
        if key in bundle['settings'] and not isinstance(bundle['settings'][key], str):
            raise ConfigureError('Default execution references must be strings.')
    return bundle


def merge_object(current, desired):
    result = deepcopy(current)
    for key, value in desired.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_object(result[key], value)
        elif key in KEYED_LISTS and isinstance(value, list):
            result[key] = merge_items(result.get(key, []), value, 'key')
        else:
            result[key] = deepcopy(value)
    return result


def merge_items(current, desired, identity):
    _unique(current, identity)
    _unique(desired, identity)
    result = deepcopy(current)
    indices = {item[identity]: i for i, item in enumerate(result)}
    for item in desired:
        if item[identity] in indices:
            index = indices[item[identity]]
            result[index] = merge_object(result[index], item)
        else:
            indices[item[identity]] = len(result)
            result.append(deepcopy(item))
    return result


def merge_runtime(current, bundle, domain):
    if not isinstance(current, dict):
        raise ConfigureError('Existing runtime settings have an unexpected structure.')
    result = merge_object(current, bundle['settings'])
    for key in ('buildConfigs', 'executionConfigs'):
        result[key] = merge_items(current.get(key, []), bundle[key], 'name')
    builds = {item['name']: item for item in result['buildConfigs']}
    executions = {item['name']: item for item in result['executionConfigs']}
    for wanted in bundle['buildConfigs']:
        build = builds[wanted['name']]
        if build.get('baseImageType') != ('EXEC' if domain == 'containers' else 'SPARK') or build.get('imageBuilderType') not in ('DOCKER', 'DKU_IN_CLUSTER', 'OPENSHIFT'):
            raise ConfigureError('Image build config requires the domain baseImageType and a supported imageBuilderType.')
    for wanted in bundle['executionConfigs']:
        execution = executions[wanted['name']]
        if not isinstance(execution.get('imageBuildConfig'), str) or execution['imageBuildConfig'] not in builds:
            raise ConfigureError('Execution imageBuildConfig must reference an existing or supplied build config in the same domain.')
        if builds[execution['imageBuildConfig']].get('baseImageType') != ('EXEC' if domain == 'containers' else 'SPARK'):
            raise ConfigureError('Referenced build config has the wrong baseImageType for this runtime domain.')
        if domain == 'containers' and execution.get('type') not in ('DOCKER', 'KUBERNETES'):
            raise ConfigureError('Container execution type must be DOCKER or KUBERNETES.')
        _validate_tree(execution)
    references = [bundle['settings'][key] for key in DEFAULT_FIELDS[domain] if key in bundle['settings']]
    engine = bundle['settings'].get('engineCreationSettings', {})
    if isinstance(engine, dict) and engine.get('executionConfig'):
        references.append(engine['executionConfig'])
    if any(name and name not in executions for name in references):
        raise ConfigureError('Default execution references must name existing or supplied execution configs in the same domain.')
    return result


def configure_runtime(client, config, domain, bundle, log, *, driver_host=None):
    bundle = deepcopy(bundle)
    host_outcomes = []
    already_present = False

    def provision(current):
        nonlocal already_present, host_outcomes
        if not isinstance(current, dict):
            raise ConfigureError('Existing runtime settings have an unexpected structure.')
        already_present = any(current.get(key) for key in (
            'buildConfigs', 'executionConfigs', *DEFAULT_FIELDS[domain],
        ))
        if already_present and domain == 'containers':
            return current
        if domain == 'spark':
            executions = current.get('executionConfigs', []) if already_present else bundle['executionConfigs']
            if driver_host is None:
                reconciled, host_outcomes = reconcile_driver_hosts(executions, config.command_timeout)
            else:
                reconciled, host_outcomes = reconcile_driver_hosts(
                    executions, config.command_timeout,
                    snapshot=lambda timeout: ({driver_host}, driver_host),
                    resolver=lambda host, timeout: set(),
                )
            if already_present:
                if host_outcomes:
                    current['executionConfigs'] = reconciled
                return current
            bundle['executionConfigs'] = reconciled
        return merge_runtime(current, bundle, domain)

    result = update_section(client, config, SECTIONS[domain], provision)
    if already_present:
        if result['status'] == 'unchanged':
            result.update(status='already_exists',
                          message=('Spark' if domain == 'spark' else 'Container')
                                  + ' configuration is already present in DSS.')
    else:
        result['build_configs'] = [item['name'] for item in bundle['buildConfigs']]
        result['execution_configs'] = [item['name'] for item in bundle['executionConfigs']]
    if host_outcomes:
        result['driver_hosts'] = host_outcomes
        for outcome in host_outcomes:
            log.record('spark_driver_host', **outcome)
    return result


BACKEND_HOST_LINE = re.compile(r'^[ \t]*(?:export[ \t]+)?DKU_BACKEND_EXT_HOST[ \t]*=', re.MULTILINE)
BACKEND_HOST_LITERAL = re.compile(
    r"""[ \t]*(?:"[A-Za-z0-9_.:-]*"|'[A-Za-z0-9_.:-]*'|[A-Za-z0-9_.:-]*)[ \t]*(#.*)?"""
)


def configure_spark(client, config, bundle, log):
    _, host = network_snapshot(config.command_timeout)
    if host is None:
        raise ConfigureError('Cannot determine a unique private IPv4 address for Spark and env-site.sh.')
    path = config.data_dir / 'bin' / 'env-site.sh'
    regular_file(path)
    try:
        before = path.read_text()
    except (OSError, UnicodeError):
        raise ConfigureError('Cannot read DSS env-site.sh.') from None
    matches = list(BACKEND_HOST_LINE.finditer(before))
    assignment = 'export DKU_BACKEND_EXT_HOST=' + host
    if not matches:
        separator = '\n' if before and not before.endswith('\n') else ''
        desired = before + separator + assignment + '\n'
    else:
        match = matches[0]
        end = before.find('\n', match.end())
        if end == -1:
            end = len(before)
        literal = BACKEND_HOST_LITERAL.fullmatch(before[match.end():end])
        if len(matches) != 1 or literal is None:
            raise ConfigureError('env-site.sh must contain at most one simple DKU_BACKEND_EXT_HOST assignment.')
        value_end = literal.start(1) if literal[1] else len(literal[0])
        value = literal[0][:value_end].strip().strip("\"'")
        exported = match[0].lstrip().startswith('export')
        if exported and value == host:
            desired = before
        else:
            comment = ' ' + literal[1] if literal[1] else ''
            desired = before[:match.start()] + assignment + comment + before[end:]

    result = configure_runtime(client, config, 'spark', bundle, log, driver_host=host)
    try:
        changed = write_atomic(path, desired, expected=before)
    except (ConfigureError, OSError, UnicodeError):
        raise ConfigureError('Spark API configuration completed, but env-site.sh could not be confirmed. '
                             'Inspect env-site.sh and rerun --configure-spark to finish the refresh.') from None
    result['env_site'] = 'updated' if changed else 'unchanged'
    if changed and result['status'] == 'already_exists':
        result.pop('message', None)
        result['status'] = 'configured'
    return result
