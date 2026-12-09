"""Allowlisted attach diagnostics: never persist arbitrary exception bodies."""
import re

# Identified errors map to fixed explanations; provider bodies/commands can
# contain keys, tokens, headers, kubeconfigs, passwords, and credential URLs.
CAUSES = [
    ('aws_access_denied', r'accessdenied|unauthorizedoperation|not authorized to perform',
     'AWS denied an operation. Review the AWS identity/role and EKS permissions.'),
    ('aws_credentials_expired', r'expiredtoken|requestexpired|token has expired|security token.*expired',
     'AWS credentials have expired. Refresh the configured credentials or role session.'),
    ('aws_credentials_missing', r'nocredentialserror|unable to locate credentials|no credentials|partialcredentialserror',
     'AWS credentials are missing or incomplete in the DSS service-account environment or plugin configuration.'),
    ('aws_credentials_invalid', r'invalidclienttokenid|unrecognizedclient|signaturedoesnotmatch|invalidaccesskeyid|security token.*invalid',
     'AWS rejected the supplied credentials/signature. Check the identity, session token, region, and host clock.'),
    ('eks_cluster_not_found', r'resourcenotfoundexception|no cluster found|cluster.*not found|cluster.*does not exist',
     'The EKS cluster could not be found. Check its AWS name, region, and account in the DSS cluster settings.'),
    ('kubernetes_authentication', r'you must be logged in|server has asked.*credentials|unauthorized|forbidden',
     'Kubernetes access was denied. Check EKS access entries/authentication and Kubernetes RBAC.'),
    ('tls_trust', r'sslerror|certificate_verify_failed|certificate verify failed|x509:|unknown authority',
     'TLS certificate validation failed. Check trusted CAs and the cluster endpoint configuration; verification remains enabled.'),
    ('dns_resolution', r'nameresolutionerror|name or service not known|temporary failure in name resolution|failed to resolve',
     'The endpoint name could not be resolved. Check DNS and the configured endpoint/region.'),
    ('timeout', r'timeout|timed out',
     'A request timed out. The server-side attach may still be running; inspect DSS before trying again.'),
    ('network_connection', r'connectionerror|connection refused|network is unreachable|no route to host|endpointconnectionerror|could not connect to the endpoint',
     'The endpoint could not be reached. Check private endpoint routing, VPC/security groups, and network access; the outcome may be uncertain.'),
    ('missing_local_tool', r'filenotfounderror|command not found|no such file or directory|executable.*not found',
     'A local executable or file is missing. Check the EKS plugin code environment and required AWS/Kubernetes tools.'),
    ('invalid_configuration', r'invalidparameter|validationerror|paramvalidationerror|missing required parameter|invalid configuration',
     'The provider rejected configuration. Review the EKS cluster settings in DSS.'),
]


def diagnose(error):
    response_status = getattr(getattr(error, 'response', None), 'status_code', None)
    if type(response_status) is int and response_status in (401, 403):
        return {'code': 'dss_api_access_denied', 'reason': 'The DSS API denied the request. Check API permissions and the cluster access settings.',
                'error_type': type(error).__name__, 'http_status': response_status}
    text = (type(error).__name__ + ': ' + str(error))[:20000]
    for code, pattern, reason in CAUSES:
        if re.search(pattern, text, re.I):
            diagnostic = {'code': code, 'reason': reason}
            break
    else:
        diagnostic = {'code': 'unclassified_error',
                      'reason': 'DSS or the EKS plugin reported an error. Inspect the cluster operation details in DSS for the exact provider message; arbitrary exception contents were not logged.'}
    diagnostic['error_type'] = type(error).__name__
    status = getattr(getattr(error, 'response', None), 'status_code', None)
    if type(status) is int:
        diagnostic['http_status'] = status
        if diagnostic['code'] == 'unclassified_error' and status in (401, 403):
            diagnostic.update(code='dss_api_access_denied', reason='The DSS API denied the request. Check API permissions and the cluster access settings.')
    return diagnostic
