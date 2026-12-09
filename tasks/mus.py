"""Enable MUS without replacing existing identity/group mapping rules."""
from lib.security_config import mus_settings
from lib.settings import update_section


def configure_mus(client, config):
    values = mus_settings(config)
    # Root preparation validates security-config.ini. The service account may
    # not traverse /etc/dataiku-security; API configuration must not require it.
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
    result['os_setup_validation'] = 'Separate root setup is required; this API task does not inspect root-only security files.'
    return result
