#!/usr/bin/env python3
"""Prepare local MUS security as root; no API calls or automatic service control."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.hostsetup import main

if __name__ == '__main__':
    sys.exit(main('MUS', __file__))
