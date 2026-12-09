"""Enable MUS without replacing existing identity/group mapping rules."""
from pathlib import Path
import re

from lib.config import ConfigureError
from lib.hostfiles import read_ini
from lib.security_config import mus_settings
from lib.settings import update_section


def configure_mus(client, config, security_root=Path('/etc/dataiku-security')):
    values = mus_settings(config)
    ini = read_ini((config.data_dir / 'install.ini').read_text())
    ids = {ini.get(s, 'installid') for s in ini.sections() if ini.has_option(s, 'installid')}
    if len(ids) != 1 or not re.fullmatch(r'[A-Za-z0-9_-]+', next(iter(ids), '')):
        raise ConfigureError('Cannot identify this DSS installation for MUS validation.')
    if not (security_root / next(iter(ids)) / 'security-config.ini').is_file():
        raise ConfigureError('MUS security configuration was not found. Run the root MUS setup helper first.')
    preserved_rules = False
    def transform(current):
        nonlocal preserved_rules
        current['enabled'] = True
        if current.get('userRules'):
            preserved_rules = True
        else:
            if values['auto_create_users']:
                current['userRules'] = [{'scope': 'GLOBAL', 'type': 'REGEXP_RULE', 'ruleFrom': '(.*)',
                                         'targetUnix': values['auto_created_users_prefix'] + '$1'}]
            else:
                current['userRules'] = [{'type': 'IDENTITY'}]
        if not current.get('groupRules'):
            current['groupRules'] = [{'type': 'IDENTITY'}]
        return current
    result = update_section(client, config, 'impersonation', transform)
    result['identity_mapping'] = ('Existing user rules preserved; verify them against your intended UNIX accounts.'
                                  if preserved_rules else 'Default user/group rules initialized.')
    return result
