#!/usr/bin/env python3
"""Single checkout launcher; no package installation is required."""
import sys
# Prevent checkout __pycache__ before the CLI selects private runtime storage.
sys.dont_write_bytecode = True
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
from dss_configure.cli import main

if __name__ == '__main__':
    sys.exit(main())
