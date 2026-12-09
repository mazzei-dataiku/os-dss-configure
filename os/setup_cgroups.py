#!/usr/bin/env python3
"""Prepare cgroups v2 as root via standalone boot settings or direct FM delegation."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.hostsetup import main

if __name__ == '__main__':
    sys.exit(main('cgroups', __file__))
