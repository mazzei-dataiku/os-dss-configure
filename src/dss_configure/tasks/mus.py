"""Enable MUS and optionally prioritize an explicit global prefix mapping."""
from dss_configure.lib.security_config import mus_settings
from dss_configure.lib.settings import update_section


def configure_mus(client, config):
    values = mus_settings(config)
    # Root preparation validates security-config.ini. The service account may
    # not traverse /etc/dataiku-security; API configuration must not require it.
    preserved_rules = False
    def transform(current):
        nonlocal preserved_rules
        current['enabled'] = True
        if values['user_mapping'] == 'prefix':
            desired = {'scope': 'GLOBAL', 'type': 'REGEXP_RULE', 'ruleFrom': '(.*)',
                       'targetUnix': values['auto_created_users_prefix'] + '$1', 'targetHadoop': ''}
            rules = current.setdefault('userRules', [])
            index = next((i for i, rule in enumerate(rules)
                          if all(rule.get(key) == desired[key] for key in ('scope', 'type', 'ruleFrom', 'targetUnix'))
                          and not rule.get('targetHadoop')), None)
            # Move an equivalent rule to rank 1, keeping its extra attributes.
            # Other rules survive in order, even though the catch-all shadows them.
            first = rules.pop(index) if index is not None else desired
            current['userRules'] = [first] + rules
        elif current.get('userRules'):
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
    result['identity_mapping'] = ('Global prefix mapping is first; other user rules are retained behind it and may be shadowed.'
                                  if values['user_mapping'] == 'prefix' else
                                  'Existing user rules preserved; verify them against your intended UNIX accounts.'
                                  if preserved_rules else 'Default user/group rules initialized.')
    if values['user_mapping'] == 'prefix':
        result['user_mapping'] = {'scope': 'GLOBAL', 'pattern': '(.*)',
                                  'unix_replacement': values['auto_created_users_prefix'] + '$1'}
    if config.service_manager == 'fleet_manager':
        result['fleet_manager'] = 'Cloud Stacks may overwrite identity rules; persist this mapping through the managed template/startup process.'

    result['os_setup_validation'] = 'Separate root setup is required; this API task does not inspect root-only security files.'
    return result
