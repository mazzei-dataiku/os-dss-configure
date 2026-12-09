"""Resolve private definitions, retaining compatibility with older local/ files."""
from pathlib import Path
import json
import re

from dss_configure.lib.config import ConfigureError


def definition_file(selector, root):
    if not isinstance(selector, str) or not re.fullmatch(r'(?:local/)?[A-Za-z0-9][A-Za-z0-9_.-]*', selector):
        raise ConfigureError('Choose a definition filename using letters, numbers, periods, hyphens, or underscores. The legacy local/ prefix is also accepted.')
    root = Path(root).resolve()
    name = selector if selector.endswith('.json') else selector + '.json'
    candidates = [root / name]
    if not selector.startswith('local/'):
        candidates.append(root / 'local' / name)
    chosen = next((path for path in candidates if path.exists() or path.is_symlink()), candidates[0])
    resolved = chosen.resolve()
    if root not in resolved.parents:
        raise ConfigureError('Definition must stay under its definitions object directory.')
    return resolved


def read_definition(selector, root):
    """Report actionable file errors without displaying JSON/credential values."""
    try:
        path = definition_file(selector, root)
    except PermissionError:
        raise ConfigureError('Permission denied while locating a definition under ' + str(Path(root).absolute()) + '. Check directory traversal permissions for the DSS account.') from None
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise ConfigureError('Definition file not found: ' + str(path) + '. Create your JSON from the corresponding examples folder before retrying.') from None
    except PermissionError:
        raise ConfigureError('Permission denied reading definition: ' + str(path) + '. Check file ownership and directory permissions for the DSS account.') from None
    except IsADirectoryError:
        raise ConfigureError('Expected a JSON file but found a directory: ' + str(path)) from None
    except UnicodeError:
        raise ConfigureError('Definition is not valid UTF-8 text: ' + str(path)) from None
    except OSError as error:
        raise ConfigureError('Cannot read definition: ' + str(path) + ' (OS errno ' + str(error.errno) + ').') from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ConfigureError('Invalid JSON in ' + str(path) + ' at line ' + str(error.lineno) + ', column ' + str(error.colno) + '. File contents suppressed.') from None
