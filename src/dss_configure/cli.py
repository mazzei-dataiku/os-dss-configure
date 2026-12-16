#!/usr/bin/env python3
"""Local DSS configuration entry point. No API operations occur on import."""
import argparse
import json
import os
import shlex
import sys
from pathlib import Path

from dss_configure.bootstrap import bootstrap
from dss_configure.paths import project_root
from dss_configure.lib.runtime import activate_cache
from dss_configure.lib.auth import temporary_admin_key
from dss_configure.lib.client import api_client
from dss_configure.lib.config import ConfigureError, load_config
from dss_configure.tasks.mus import configure_mus
from dss_configure.tasks.cgroups import configure_cgroups, definition_path as cgroups_definition_path
from dss_configure.lib.runlog import RunLog, error_summary
from dss_configure.tasks.docker import build_base_image, check_push_prerequisites, load_image
from dss_configure.tasks.plugins import install_plugins, load_install_list
from dss_configure.tasks.clusters import (ClusterNotFound, attach_cluster, cluster_id_from_definition,
                                          cluster_path, load_cluster, register_and_attach, resolve_cluster_id)
from dss_configure.tasks.connections import add_connection, load_connection
from dss_configure.tasks.messaging_channels import add_channel, load_channel, prompt_channel_credential, CREDENTIAL_FIELDS
from dss_configure.lib.definitions import definition_file
from dss_configure.tasks.runtime_configs import load_runtime_definitions, configure_runtime, configure_spark
from dss_configure.lib.feature_setup import FEATURES, enable_feature
from dss_configure.lib.passwords import environment_password, prompt_encrypt_password, prompt_encrypt_save


def build_parser():
    parser = argparse.ArgumentParser(
        prog="dss_configure.py",
        description="Prepare local definitions or administer local DSS using a temporary admin key.",
        usage="%(prog)s ACTION [credential helper]",
        epilog="Choose one action. Credential helpers only work with connection or channel creation.")
    parser._optionals.title = "Setup & Test"
    setup_group = parser._optionals
    os_group = parser.add_argument_group("OS Actions")
    dss_group = parser.add_argument_group("DSS Actions")
    actions = parser.add_mutually_exclusive_group(required=True)

    def add_action(group, *arguments, **keywords):
        action = actions.add_argument(*arguments, **keywords)
        if action in parser._optionals._group_actions:
            parser._optionals._group_actions.remove(action)
        group._group_actions.append(action)
        return action

    add_action(setup_group, "--setup", action="store_true", help="Interactively create/update local config.json; no DSS connection required.")
    add_action(setup_group, "--test", action="store_true",
               help="Connect to DSS and print instance information as JSON.")
    add_action(os_group, "--setup-mus-os", action="store_true", help="Prepare MUS as root on Linux with DSS stopped; no API calls.")
    add_action(os_group, "--setup-cgroups-os", action="store_true", help="Prepare cgroups as root on Linux with DSS stopped; no API calls.")
    add_action(dss_group, "--enable", choices=FEATURES, metavar="FEATURE", help="Prepare missing local JSON examples and print edit/run hints; no DSS/API/config prerequisite. Choices: " + ", ".join(FEATURES))
    add_action(dss_group, "--add-connection", metavar="DEFINITION",
               help="Create if absent from definitions/connections/DEFINITION.json; see examples/connections/README.md.")
    add_action(dss_group, "--add-messaging-channel", metavar="DEFINITION",
               help="Create a messaging channel from definitions/messaging_channels/DEFINITION.json; see examples/messaging_channels/README.md.")
    add_action(dss_group, "--add-cluster", metavar="DEFINITION",
               help="Register from definitions/clusters/DEFINITION.json, then try attachment once; attach failures warn.")
    add_action(dss_group, "--attach-cluster", metavar="DEFINITION",
               help="Retry Start/Attach for a registered cluster selected from definitions/clusters/DEFINITION.json; direct DSS IDs are also accepted.")
    add_action(dss_group, "--build-base-image", metavar="DEFINITION",
               help="Build a named definition from definitions/docker/ using registry-build or CDN-use mode.")
    add_action(dss_group, "--push-base-images", action="store_true",
               help="Push configured Kubernetes container and Spark base images through DSS and wait for completion.")
    add_action(dss_group, "--install-plugins", action="store_true",
               help="Ensure plugins from definitions/plugins/install_list.json and their required code environments are installed.")
    add_action(dss_group, "--configure-containers", action="store_true", help="Provision container settings from definitions/containers/ if no container configuration exists.")
    add_action(dss_group, "--configure-spark", action="store_true", help="Provision Spark settings and refresh the driver IP in DSS and env-site.sh.")
    add_action(dss_group, "--configure-mus", action="store_true", help="Enable MUS after root setup; mus.user_mapping selects preserving rules or a global prefix mapping.")
    add_action(dss_group, "--configure-cgroups", action="store_true", help="Configure cgroups v2 from JSON after root boot setup; memory budget comes from config.json.")
    credential_group = parser.add_argument_group("Credential helpers")
    passwords = credential_group.add_mutually_exclusive_group()
    passwords.add_argument("--pass", dest="prompt_password", action="store_true",
                        help="Prompt for a credential and encrypt it with local DSS before creation. Messaging channels also save it to JSON.")
    passwords.add_argument("--get-pass", dest="password_env", metavar="ENV_VARIABLE",
                           help="Read a credential from an exported variable and encrypt it before creation. Messaging channels also save it to JSON.")
    return parser


def run(args, log):
    stage = 'configuration loading'
    try:
        log.record('step', stage=stage)
        config = load_config(project_root() / "config.json")
        definition = None
        definitions_dir = project_root() / 'definitions/connections'
        if args.add_connection:
            stage = 'connection definition loading'
            log.record('step', stage=stage, definition=args.add_connection)
            definition = load_connection(args.add_connection, definitions_dir)
        elif args.add_messaging_channel:
            stage = 'messaging channel definition loading'
            log.record('step', stage=stage, definition=args.add_messaging_channel)
            definition = load_channel(args.add_messaging_channel, project_root() / 'definitions/messaging_channels')
        elif args.add_cluster:
            stage = 'cluster definition loading'
            log.record('step', stage=stage, definition=args.add_cluster)
            definition = load_cluster(args.add_cluster, project_root() / 'definitions/clusters')
        elif args.attach_cluster:
            path = cluster_path(args.attach_cluster, project_root() / 'definitions/clusters')
            if path.exists() or path.is_symlink():
                stage = 'cluster definition loading'
                log.record('step', stage=stage, definition=args.attach_cluster)
                definition = load_cluster(args.attach_cluster, project_root() / 'definitions/clusters')
        elif args.build_base_image:
            stage = 'Docker definition loading'
            log.record('step', stage=stage, definition=args.build_base_image)
            definition = load_image(args.build_base_image, project_root() / 'definitions/docker')
        elif args.configure_containers or args.configure_spark:
            domain = 'containers' if args.configure_containers else 'spark'
            stage = domain + ' definition loading'
            log.record('step', stage=stage)
            definition = load_runtime_definitions(domain, project_root() / 'definitions' / domain)
        elif args.install_plugins:
            stage = 'plugin install list loading'
            log.record('step', stage=stage)
            definition = load_install_list(project_root() / 'definitions/plugins')
            if not definition:
                result = {'status': 'completed', 'failed': 0, 'plugins': []}
                log.record('result', result=result)
                print(json.dumps(result, indent=2))
                return 0
        stage = 'DSS runtime bootstrap'
        log.record('step', stage=stage, data_dir=str(config.data_dir), interpreter=str(config.interpreter))
        runtime = bootstrap(config)
        log.record('runtime', endpoint=config.url, **runtime)
        if args.build_base_image:
            stage = 'Docker base image build'
            log.record('step', stage=stage)
            result = build_base_image(config, args.build_base_image, definition, project_root() / 'definitions/docker', runtime, log)
            log.record('result', result=result)
            print(json.dumps(result, indent=2))
            return 0
        stage = 'temporary admin key creation'
        log.record('step', stage=stage)
        with temporary_admin_key(config, on_event=log.record) as key:
            stage = 'API client initialization'
            log.record('step', stage=stage)
            with api_client(config, key) as client:
                stage = ('instance information request' if args.test else 'MUS API configuration' if args.configure_mus else 'cgroups API configuration' if args.configure_cgroups else 'cluster registration' if args.add_cluster else 'cluster attachment' if args.attach_cluster else 'plugin installation' if args.install_plugins else 'messaging channel creation' if args.add_messaging_channel else 'container settings configuration' if args.configure_containers else 'Spark settings configuration' if args.configure_spark else 'base image push preflight' if args.push_base_images else 'connection creation')
                log.record('step', stage=stage)
                if args.test:
                    result = client.get_instance_info().raw
                elif args.add_messaging_channel:
                    def prepare_channel_credential():
                        nonlocal stage
                        stage = 'messaging credential encryption and JSON save'
                        log.record('step', stage=stage)
                        value = environment_password(args.password_env) if args.password_env else prompt_channel_credential(definition['channel_type'])
                        path = definition_file(args.add_messaging_channel, project_root() / 'definitions/messaging_channels')
                        field = CREDENTIAL_FIELDS[definition['channel_type']]
                        prompt_encrypt_save(config, path, definition, password=value,
                                            section='channel_configuration', field=field,
                                            identity_fields=('channel_id', 'channel_type'))
                        log.record('credential_saved', definition=args.add_messaging_channel)
                        stage = 'messaging channel creation'
                        log.record('step', stage=stage)
                        return definition['channel_configuration'][field]
                    result = add_channel(client, definition, password_provider=prepare_channel_credential if (args.prompt_password or args.password_env) else None)
                elif args.push_base_images:
                    push = getattr(client, 'push_base_images', None)
                    if not callable(push):
                        raise ConfigureError('The installed DSS API client does not support push_base_images.')
                    check_push_prerequisites(client, config, runtime, log)
                    stage = 'base image push submission'
                    log.record('step', stage=stage)
                    future = push()
                    stage = 'base image push completion'
                    log.record('step', stage=stage)
                    future.wait_for_result()
                    result = {'status': 'completed'}
                elif args.configure_containers:
                    result = configure_runtime(client, config, 'containers', definition, log)
                elif args.configure_spark:
                    result = configure_spark(client, config, definition, log)
                elif args.configure_mus:
                    result = configure_mus(client, config)
                elif args.configure_cgroups:
                    result = configure_cgroups(client, config, cgroups_definition_path(project_root()))
                elif args.add_cluster:
                    result = register_and_attach(client, definition, log, timeout=config.command_timeout)
                elif args.install_plugins:
                    result = install_plugins(client, config, definition, log)
                elif args.attach_cluster:
                    try:
                        if definition is not None:
                            cluster_id = cluster_id_from_definition(client, definition)
                        else:
                            cluster_id = resolve_cluster_id(client, args.attach_cluster, id_only=True)
                    except ClusterNotFound as error:
                        selector = args.attach_cluster if definition is not None else 'my-eks'
                        command = 'python3 dss_configure.py --add-cluster ' + shlex.quote(selector)
                        if definition is None:
                            command = ('Create or select a local cluster definition first. For the default my-eks definition, run: '
                                       + command)
                        else:
                            command = 'To register and start it, run: ' + command
                        raise ConfigureError(str(error) + ' ' + command) from None
                    result = attach_cluster(client, cluster_id, log, timeout=config.command_timeout)
                else:
                    def prepare_password():
                        nonlocal stage
                        stage = 'connection password encryption'
                        log.record('step', stage=stage)
                        password = environment_password(args.password_env) if args.password_env else None
                        definition['params']['password'] = prompt_encrypt_password(config, password)
                        stage = 'connection creation'
                        log.record('step', stage=stage)
                    result = add_connection(client, definition, prepare=prepare_password if (args.prompt_password or args.password_env) else None)
                stage = 'API session closure'
            stage = 'temporary admin key deletion'
            log.record('step', stage=stage)
        stage = 'result serialization'
        # Serialize before success is reported. Console output remains the raw
        # requested result; the persistent log redacts recognized secret fields.
        output = json.dumps(result, indent=2)
        log.record('result', result=result)
        print(output)
        if (args.add_cluster or args.attach_cluster) and isinstance(result, dict) and 'warning' in result:
            level = 'ERROR' if args.attach_cluster else 'WARNING'
            print(level + ': ' + result['warning']['reason'], file=sys.stderr)
            if args.attach_cluster:
                return 1
        if args.install_plugins and result.get('failed'):
            print('WARNING: Some plugins or code environments failed. Review the per-plugin diagnostics in this run log and the Plugins GUI.', file=sys.stderr)
            return 1
        return 0
    except ConfigureError as error:
        log.failure(error, stage)
        log.record('failure_detail', message=str(error))
        print('ERROR: ' + str(error), file=sys.stderr)
    except KeyboardInterrupt as error:
        log.failure(error, stage)
        print('ERROR: Interrupted; temporary-key cleanup was attempted if the key was acquired.', file=sys.stderr)
    except Exception as error:
        log.failure(error, stage)
        print('ERROR: ' + error_summary(error, stage), file=sys.stderr)
    return 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if not argv:
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    if (args.prompt_password or args.password_env) and not (args.add_connection or args.add_messaging_channel):
        parser.error("--pass and --get-pass require --add-connection or --add-messaging-channel")
    if args.setup_mus_os or args.setup_cgroups_os:
        from dss_configure.host.setup import main as host_main
        operation = 'MUS' if args.setup_mus_os else 'cgroups'
        flag = '--setup-mus-os' if args.setup_mus_os else '--setup-cgroups-os'
        return host_main(operation, project_root() / 'dss_configure.py', [], project=project_root(), invocation=[flag])
    try:
        archived = activate_cache(project_root())
        if archived:
            print('Preserved legacy logs/cache under: ' + str(project_root() / 'runtime'), file=sys.stderr)
    except ConfigureError as error:
        print('ERROR: ' + str(error), file=sys.stderr)
        return 1
    except OSError:
        print('ERROR: Cannot prepare private runtime logs/cache. Check ownership, permissions, and legacy paths; no DSS operation started.', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('ERROR: Runtime preparation interrupted; rerun to complete preserved log/cache moves.', file=sys.stderr)
        return 1
    if args.setup:
        from dss_configure.setup_config import main as setup_main
        return setup_main([], project=project_root())
    if args.enable:
        try:
            enable_feature(args.enable, project_root())
            return 0
        except ConfigureError as error:
            print('ERROR: ' + str(error), file=sys.stderr)
        except OSError:
            print('ERROR: Cannot prepare local definitions; check filesystem permissions. Existing files were not overwritten. Rerun to complete any missing copies.', file=sys.stderr)
        except KeyboardInterrupt:
            print('ERROR: Feature setup interrupted; existing files were not overwritten. Rerun to complete missing copies.', file=sys.stderr)
        return 1
    try:
        log = RunLog(project_root(), argv)
    except (OSError, ConfigureError):
        print('ERROR: Cannot create a private run log in the toolkit runtime/logs/ directory; check ownership and permissions.', file=sys.stderr)
        return 1
    if os.environ.get('DSS_CONFIGURE_LOG_ANNOUNCED') != str(log.path):
        print('Run log: ' + str(log.path), file=sys.stderr, flush=True)
        os.environ['DSS_CONFIGURE_LOG_ANNOUNCED'] = str(log.path)
    status = 1
    try:
        status = run(args, log)
        return status
    except SystemExit as error:
        status = error.code if isinstance(error.code, int) else 1
        raise
    finally:
        try:
            log.record('exit', status=status)
        finally:
            log.close()


if __name__ == '__main__':
    sys.exit(main())
