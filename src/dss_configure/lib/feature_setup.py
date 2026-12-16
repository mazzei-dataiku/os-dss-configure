"""Prepare private definition examples and print instructions, without DSS access."""
import json
import os
from pathlib import Path
import shlex
import tempfile

from dss_configure.lib.config import ConfigureError

# Explicit destination names keep generated hints consistent with the loaders.
FEATURE_FILES = {
    'connections': [('connections/example-snowflake.json', 'connections/my-snowflake.json')],
    'messaging-channels': [('messaging_channels/example-smtp.json', 'messaging_channels/corporate-smtp.json'),
                           ('messaging_channels/example-ses.json', 'messaging_channels/corporate-ses.json'),
                           ('messaging_channels/example-teams.json', 'messaging_channels/teams-notifications.json'),
                           ('messaging_channels/example-slack.json', 'messaging_channels/slack-notifications.json')],
    'clusters': [('clusters/example-eks.json', 'clusters/my-eks.json')],
    'plugins': [('plugins/example-install-list.json', 'plugins/install_list.json')],
    'docker': [('docker/example-exec-python.json', 'docker/exec-base-python.json'),
               ('docker/example-exec-r.json', 'docker/exec-base-r.json'),
               ('docker/example-exec-slim.json', 'docker/exec-slim.json'),
               ('docker/example-exec-cdn.json', 'docker/exec-base-cdn.json'),
               ('docker/example-spark.json', 'docker/spark-base.json'),
               ('docker/example-api.json', 'docker/api-base.json'),
               ('docker/example-cde.json', 'docker/cde-base.json')],
    'containers': [],
    'spark': [],
    'cgroups': [('cgroups/example-cgroups-v2.json', 'cgroups/cgroups-v2.json')],
    'mus': []
}
FEATURES = tuple(FEATURE_FILES)
RUN_COMMANDS = {
    'connections': ['python3 dss_configure.py --add-connection my-snowflake --pass'],
    'messaging-channels': ['python3 dss_configure.py --add-messaging-channel corporate-smtp --pass',
                           'python3 dss_configure.py --add-messaging-channel corporate-ses --pass',
                           'python3 dss_configure.py --add-messaging-channel teams-notifications --pass',
                           'python3 dss_configure.py --add-messaging-channel slack-notifications --pass'],
    'clusters': ['python3 dss_configure.py --add-cluster my-eks'],
    'plugins': ['python3 dss_configure.py --install-plugins'],
    'containers': ['python3 dss_configure.py --configure-containers'],
    'spark': ['python3 dss_configure.py --configure-spark'],
    'docker': ['python3 dss_configure.py --build-base-image ' + name for name in ('exec-base-python', 'exec-base-r', 'exec-slim', 'exec-base-cdn', 'spark-base', 'api-base', 'cde-base')],
    'cgroups': ['python3 dss_configure.py --configure-cgroups'],
    'mus': ['python3 dss_configure.py --configure-mus']
}
NOTES = {
    'connections': 'Edit the DSS connection name/account and settings; --pass encrypts and saves the prompted password. --get-pass ENV_VARIABLE is also available.',
    'messaging-channels': 'Choose the channel(s) you need. Edit channel_id and SMTP/SES/webhook settings; SES needs an AWS access key ID and region/endpoint. --pass encrypts/saves the credential; --get-pass ENV_VARIABLE is also available.',
    'clusters': 'Edit the DSS name, existing AWS EKS cluster name, and region. The EKS plugin must be installed. --add-cluster registers and attempts attachment; it does not provision EKS.',
    'plugins': 'Edit the plugin ID list. Installation may build required plugin code environments.',
    'docker': 'Review image tags and sources, then choose only the builds you need. Requires Linux/Docker access; CDN builds download/load images. Rebuilds remove matching local output tags before building.',
    'containers': 'Replace the dummy ECR registry. Review namespaces, resources, access, and settings.json default selections. The configure command applies the initial settings only when no build, execution, or selected default configuration exists in DSS.',
    'spark': 'Replace the dummy ECR registry. Review resources, managed AWS credentials, and settings.json default selections. The configure command applies initial settings or refreshes the driver IP in DSS and env-site.sh.',
    'cgroups': 'Choose cgroups.memory_limit in config.json and complete MUS first. The local template is optional; this creates a private placement override.',
    'mus': 'Use dss_configure.py --setup to review dss_user, service_manager, and mus settings. Existing security settings are preserved by the separate setup commands.'
}


def _check_components(root, path):
    """Refuse symlinked/non-directory parents without inspecting file contents."""
    current = root
    parts = path.relative_to(root).parts
    for index, part in enumerate(parts):
        current = current / part
        if current.is_symlink():
            raise ConfigureError('Feature setup refuses symlinked definition paths; existing files were not overwritten.')
        if current.exists() and (not current.is_dir() if index < len(parts) - 1 else not current.is_file()):
            raise ConfigureError('A definition path has the wrong file/directory type; existing files were not overwritten.')


def _directory(root, path):
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise ConfigureError('Feature setup refuses symlinked definition directories.')
        current.mkdir(mode=0o700, exist_ok=True)
        if not current.is_dir():
            raise ConfigureError('Cannot create a definition directory.')


def _copy_missing(root, destination, content):
    _directory(root, destination.parent)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.enable-', delete=False) as stream:
            temporary = Path(stream.name)
            os.fchmod(stream.fileno(), 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            # Atomic publication without replacement, even if another setup wins.
            os.link(temporary, destination)
        except FileExistsError:
            _check_components(root, destination)
            return 'kept'
        return 'created'
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def enable_feature(feature, project, output=print):
    if feature not in FEATURE_FILES:
        raise ConfigureError('Unknown feature. Use --help for supported --enable choices.')
    project = Path(project).resolve()
    examples = project / 'examples'
    definitions = project / 'definitions'
    files = list(FEATURE_FILES[feature])
    if feature in ('containers', 'spark'):
        paths = [examples / feature / 'settings.json']
        for directory in ('build-configs', 'execution-configs'):
            paths.extend(sorted((examples / feature / directory).glob('*.json')))
        files = [(str(path.relative_to(examples)), str(path.relative_to(examples))) for path in paths]
    plan = []
    # Preflight all paths/sources before creating any directories or files.
    for source_name, destination_name in files:
        source = examples / source_name
        if examples.resolve() not in source.resolve().parents or not source.is_file():
            raise ConfigureError('A required feature example is missing or outside examples/. Restore tracked examples and retry.')
        destination = definitions / destination_name
        _check_components(project, destination)
        legacy = destination.parent / 'local' / destination.name
        if feature not in ('containers', 'spark') and not destination.exists() and (legacy.exists() or legacy.is_symlink()):
            _check_components(project, legacy)
            destination = legacy
        if destination.exists():
            plan.append((destination, None))
            continue
        try:
            content = source.read_bytes()
            json.loads(content)
        except (OSError, UnicodeError, ValueError):
            raise ConfigureError('Cannot read a valid tracked JSON example; no definitions copied.') from None
        plan.append((destination, content))
    outcomes = []
    for destination, content in plan:
        status = 'kept' if content is None else _copy_missing(project, destination, content)
        outcomes.append((destination, status))
    output('Prepared local files for ' + feature + '. No DSS settings were applied.')
    for destination, status in outcomes:
        output(status.capitalize() + ': ' + str(destination.relative_to(project)))
    output('\nNext steps (review/edit before running):')
    output('cd ' + shlex.quote(str(project)))
    output('python3 dss_configure.py --setup  # Review machine settings; needed before apply commands.')
    output(NOTES[feature])
    for destination, _ in outcomes:
        output('vi ' + shlex.quote(str(destination.relative_to(project))))
    if feature in ('mus', 'cgroups'):
        helper = '--setup-mus-os' if feature == 'mus' else '--setup-cgroups-os'
        output('Stop DSS explicitly, then as root: python3 dss_configure.py ' + helper)
        output('Start DSS explicitly, then as the DSS service account run:')
    else:
        output('Run the command(s) you need after editing:')
    for command in RUN_COMMANDS[feature]:
        output(command)
    readme = 'README.md' if feature == 'mus' else 'examples/' + ('messaging_channels' if feature == 'messaging-channels' else feature) + '/README.md'
    output('Instructions: ' + readme)
    output('Rerun --enable after pulls to add missing examples. Existing files are never updated automatically.')
    return {status: sum(actual == status for _, actual in outcomes) for status in ('created', 'kept')}
