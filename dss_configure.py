#!/usr/bin/env python3
"""Local DSS configuration entry point. No API operations occur on import."""
import argparse
import json
import os
import sys
from pathlib import Path

from bootstrap import bootstrap
from lib.auth import temporary_admin_key
from lib.client import api_client
from lib.config import ConfigureError, load_config
from lib.runlog import RunLog, error_summary
from tasks.connections import add_connection, load_connection


def build_parser():
    parser = argparse.ArgumentParser(description="Use a temporary admin key for local DSS administration.")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--test", action="store_true",
                        help="Connect to DSS and print instance information as JSON.")
    actions.add_argument("--add-connection", metavar="DEFINITION",
                         help="Create a connection from definitions/connections/DEFINITION.json; never overwrite.")
    return parser


def run(args, log):
    stage = 'configuration loading'
    try:
        log.record('step', stage=stage)
        config = load_config(Path(__file__).resolve().with_name("config.json"))
        definition = None
        if args.add_connection:
            stage = 'connection definition loading'
            log.record('step', stage=stage, definition=args.add_connection)
            definition = load_connection(args.add_connection, Path(__file__).resolve().parent / 'definitions/connections')
        stage = 'DSS runtime bootstrap'
        log.record('step', stage=stage, data_dir=str(config.data_dir), interpreter=str(config.interpreter))
        runtime = bootstrap(config)
        log.record('runtime', endpoint=config.url, **runtime)
        stage = 'temporary admin key creation'
        log.record('step', stage=stage)
        with temporary_admin_key(config, on_event=log.record) as key:
            stage = 'API client initialization'
            log.record('step', stage=stage)
            with api_client(config, key) as client:
                stage = 'instance information request' if args.test else 'connection creation'
                log.record('step', stage=stage)
                result = client.get_instance_info().raw if args.test else add_connection(client, definition)
                stage = 'API session closure'
            stage = 'temporary admin key deletion'
            log.record('step', stage=stage)
        stage = 'result serialization'
        # Serialize before success is reported. Console output remains the raw
        # requested result; the persistent log redacts recognized secret fields.
        output = json.dumps(result, indent=2)
        log.record('result', result=result)
        print(output)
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
    try:
        log = RunLog(Path(__file__).resolve().parent, argv)
    except OSError:
        print('ERROR: Cannot create a private run log in the toolkit logs/ directory; check ownership and permissions.', file=sys.stderr)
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
