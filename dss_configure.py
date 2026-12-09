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
from tasks.connections import clone_connection


def main(argv=None):
    parser = argparse.ArgumentParser(description="Use a temporary admin key for local DSS administration.")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().with_name("config.json"))
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--test", action="store_true", help="Print get_instance_info().raw as JSON; no connection changes.")
    actions.add_argument("--clone-connection", nargs=2, metavar=("SOURCE", "NEW_NAME"), help="Clone a connection on this instance; refuse existing targets.")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        bootstrap(config)
        with temporary_admin_key(config) as key:
            with api_client(config, key) as client:
                if args.test:
                    result = client.get_instance_info().raw
                else:
                    result = clone_connection(client, *args.clone_connection)
        # Emit success only after cleanup completes successfully.
        print(json.dumps(result, indent=2))
        return 0
    except ConfigureError as error:
        print("ERROR: " + str(error), file=sys.stderr)
    except KeyboardInterrupt:
        print("ERROR: Interrupted; temporary-key cleanup was attempted if the key was acquired.", file=sys.stderr)
    except Exception:
        # SDK exceptions may contain request bodies or credentials. Do not echo them.
        print("ERROR: DSS operation failed. Check connectivity, TLS trust, permissions, and DSS logs. Sensitive exception details suppressed.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
