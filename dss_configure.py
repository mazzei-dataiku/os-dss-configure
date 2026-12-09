#!/usr/bin/env python3
"""Local DSS configuration entry point. No API operations occur on import."""
import argparse
import json
import sys
from pathlib import Path

from bootstrap import bootstrap
from lib.auth import temporary_admin_key
from lib.client import api_client
from lib.config import ConfigureError, load_config
from lib.runlog import RunLog, error_summary
from tasks.connections import clone_connection


def build_parser():
    parser = argparse.ArgumentParser(description="Use a temporary admin key for local DSS administration.")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().with_name("config.json"),
                        help="Use another machine-settings JSON file; default: config.json beside this script.")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--test", action="store_true", help="Print get_instance_info().raw as JSON; no connection changes.")
    actions.add_argument("--clone-connection", nargs=2, metavar=("SOURCE", "NEW_NAME"), help="Copy an existing DSS connection to NEW_NAME; does not copy data or overwrite a target.")
    return parser


def run(args, log):
    stage = 'configuration loading'
    try:
        log.record('step', stage=stage)
        config = load_config(args.config)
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
                stage = 'instance information request' if args.test else 'connection cloning'
                log.record('step', stage=stage)
                if args.test:
                    result = client.get_instance_info().raw
                else:
                    result = clone_connection(client, *args.clone_connection)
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
    print('Run log: ' + str(log.path), file=sys.stderr)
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
