"""Resolve private definitions, retaining compatibility with older local/ files."""
from pathlib import Path
import re

from lib.config import ConfigureError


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
