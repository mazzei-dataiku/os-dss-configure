"""Reconcile explicitly supplied Spark driver hosts against this Linux node."""
from copy import deepcopy
import ipaddress
import json
import re
import subprocess
import sys

from dss_configure.lib.config import ConfigureError

HOST_KEYS = {'spark.driver.host', 'spark.dku.driver.host'}
AUTO_HOST = '__LOCAL_PRIVATE_IP__'
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


def _address(value):
    try:
        ip = ipaddress.IPv4Address(value)
    except (ValueError, TypeError):
        return None
    return ip if not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved) else None


def _json_command(command, timeout):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=True)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise ConfigureError('Cannot inspect local IPv4 networking. Install iproute2 and verify host networking; no settings saved.') from None


def network_snapshot(timeout):
    interfaces = _json_command(['ip', '-j', '-4', 'address', 'show', 'up'], timeout)
    routes = _json_command(['ip', '-j', '-4', 'route', 'show', 'default'], timeout)
    return inspect_network(interfaces, routes)


def inspect_network(interfaces, routes):
    """Return eligible bound addresses and an unambiguous private replacement."""
    if not isinstance(interfaces, list) or not isinstance(routes, list):
        raise ConfigureError('Unrecognized iproute2 response; no settings saved.')
    local = set()
    private_by_device = {}
    for interface in interfaces:
        name = interface.get('ifname', '')
        if re.match(r'^(?:lo$|docker|br-|virbr|veth|cni|flannel|cali|lxc)', name):
            continue
        for info in interface.get('addr_info', []):
            ip = _address(info.get('local'))
            if info.get('scope') != 'global' or ip is None:
                continue
            local.add(str(ip))
            if any(ip in network for network in PRIVATE_NETWORKS) and not info.get('secondary', False):
                private_by_device.setdefault(name, set()).add(str(ip))
    defaults = [route for route in routes if route.get('dev') in private_by_device and route.get('type', 'unicast') == 'unicast']
    candidates = set()
    if defaults:
        metric = min(route.get('metric', 0) for route in defaults)
        for route in defaults:
            if route.get('metric', 0) == metric:
                choices = private_by_device[route['dev']]
                source = route.get('prefsrc', route.get('src'))
                candidates.update({source} if source in choices else choices)
    else:
        for choices in private_by_device.values():
            candidates.update(choices)
    replacement = next(iter(candidates)) if len(candidates) == 1 else None
    if not local:
        raise ConfigureError('No usable local IPv4 addresses found; no Spark settings saved.')
    return local, replacement


def resolve_ipv4(host, timeout):
    """Bound DNS resolution in a subprocess; do not log arbitrary resolver text."""
    script = 'import socket,json,sys; print(json.dumps(sorted({r[4][0] for r in socket.getaddrinfo(sys.argv[1],None,socket.AF_INET,socket.SOCK_STREAM)})))'
    try:
        result = subprocess.run([sys.executable, '-c', script, host], capture_output=True, text=True, timeout=timeout, check=True)
        addresses = json.loads(result.stdout)
        return {str(ipaddress.IPv4Address(value)) for value in addresses}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return set()


def reconcile_driver_hosts(executions, timeout, snapshot=None, resolver=None):
    executions = deepcopy(executions)
    requested = [(execution, item) for execution in executions for item in execution.get('conf', []) if item.get('key') in HOST_KEYS]
    if not requested:
        return executions, []
    local, replacement = (snapshot or network_snapshot)(timeout)
    resolver = resolver or resolve_ipv4
    outcomes = []
    cache = {}
    for execution, item in requested:
        value = item['value']
        ip = _address(value)
        addresses = {str(ip)} if ip is not None else set()
        if not addresses and value != AUTO_HOST and re.fullmatch(r'(?=.{1,253}\.?$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.?', value):
            if value not in cache:
                cache[value] = resolver(value, timeout)
            addresses = cache[value]
        if addresses and addresses.issubset(local):
            action = 'preserved'
        else:
            if replacement is None:
                raise ConfigureError('A Spark driver host needs replacement, but the private IPv4 address is ambiguous. Set the host property to a verified address or DNS name bound to this DSS node; no settings saved.')
            item['value'] = replacement
            action = 'refreshed'
        outcomes.append({'execution_config': execution['name'], 'property': item['key'], 'action': action})
    return executions, outcomes
