"""Host reconciliation without real DNS, networking, or DSS operations."""
from tests import ROOT
from copy import deepcopy
import json
import subprocess
import unittest
from unittest.mock import patch

from dss_configure.lib.config import ConfigureError
from dss_configure.lib.driver_host import inspect_network, network_snapshot, resolve_ipv4, reconcile_driver_hosts, AUTO_HOST


def interface(name, *addresses):
    return {'ifname':name, 'addr_info':[{'local':ip,'scope':'global'} for ip in addresses]}


class DriverHostTests(unittest.TestCase):
    def hosts(self, *values):
        keys = ('spark.driver.host', 'spark.dku.driver.host')
        return [{'name':'k8s-spark','conf':[{'key':keys[i], 'value':v, 'isFinal':False,'secret':False} for i,v in enumerate(values)]}]

    def reconcile(self, values, local=None, replacement='10.1.2.3', resolver=None):
        return reconcile_driver_hosts(self.hosts(*values), 5, snapshot=lambda timeout:(local or {'10.1.2.3'},replacement),resolver=resolver or (lambda *unused:set()))

    def test_keep_local_ip_and_dns_without_substituting_hostname(self):
        result, events = self.reconcile(['10.1.2.3','dss.internal.example'], resolver=lambda *unused:{'10.1.2.3'})
        self.assertEqual([p['value'] for p in result[0]['conf']], ['10.1.2.3','dss.internal.example'])
        self.assertTrue(all(e['action']=='preserved' for e in events))

    def test_refresh_stale_ip_dns_and_auto_marker(self):
        for value in ('10.0.0.99','old.internal.example',AUTO_HOST,'','127.0.0.1','0.0.0.0'):
            with self.subTest(value=value):
                result, events = self.reconcile([value])
                self.assertEqual(result[0]['conf'][0]['value'],'10.1.2.3')
                self.assertEqual(events[0]['action'],'refreshed')

    def test_dns_must_resolve_only_to_this_node(self):
        for answers in ({'10.1.2.3','10.8.9.10'}, {'10.1.2.3','127.0.0.1'}):
            result,_ = self.reconcile(['mixed.example'], resolver=lambda *unused:answers)
            self.assertEqual(result[0]['conf'][0]['value'],'10.1.2.3')

    def test_no_host_lines_means_no_detection_or_implicit_insertion(self):
        with patch('dss_configure.lib.driver_host.network_snapshot') as snapshot:
            result, events = reconcile_driver_hosts([{'name':'custom','conf':[{'key':'spark.executor.memory','value':'3g'}]}],5)
        snapshot.assert_not_called()
        self.assertEqual(len(result[0]['conf']),1)
        self.assertEqual(events,[])

    def test_ambiguous_replacement_fails_but_valid_user_address_is_preserved(self):
        with self.assertRaisesRegex(ConfigureError,'ambiguous'):
            self.reconcile([AUTO_HOST],replacement=None)
        result,_=self.reconcile(['10.1.2.3'],replacement=None)
        self.assertEqual(result[0]['conf'][0]['value'],'10.1.2.3')

    def test_input_and_other_properties_are_preserved(self):
        original=self.hosts(AUTO_HOST)
        before=deepcopy(original)
        reconcile_driver_hosts(original,5,snapshot=lambda timeout:({'10.1.2.3'},'10.1.2.3'))
        self.assertEqual(original,before)

    def test_default_route_picks_private_host_not_docker_bridge(self):
        local, selected=inspect_network([interface('docker0','172.17.0.1'),interface('eth0','10.1.2.3'),interface('eth1','192.168.1.2')],[{'dev':'eth0','metric':100}])
        self.assertEqual(selected,'10.1.2.3')
        self.assertNotIn('172.17.0.1',local)

    def test_route_metric_and_preferred_source(self):
        _,selected=inspect_network([interface('eth0','10.1.2.3','10.1.2.4'),interface('eth1','192.168.1.2')],[{'dev':'eth0','metric':10,'prefsrc':'10.1.2.4'},{'dev':'eth1','metric':20}])
        self.assertEqual(selected,'10.1.2.4')

    def test_equal_routes_or_multiple_primary_addresses_are_ambiguous(self):
        for interfaces,routes in [([interface('eth0','10.1.2.3','10.1.2.4')],[]),([interface('eth0','10.1.2.3'),interface('eth1','192.168.1.2')],[{'dev':'eth0'},{'dev':'eth1'}])]:
            self.assertIsNone(inspect_network(interfaces,routes)[1])

    def test_single_private_address_works_without_default_route(self):
        self.assertEqual(inspect_network([interface('eth0','10.1.2.3')],[])[1],'10.1.2.3')

    def test_loopback_link_local_and_missing_network_rejected(self):
        for addresses in [[],[interface('lo','127.0.0.1')],[interface('eth0','169.254.1.2')]]:
            with self.assertRaises(ConfigureError):
                inspect_network(addresses,[])

    def test_iproute_failure_and_dns_timeout_do_not_leak_output(self):
        with patch('dss_configure.lib.driver_host.subprocess.run',side_effect=subprocess.TimeoutExpired(['ip'],5,output='private-credential')):
            with self.assertRaises(ConfigureError) as error:
                network_snapshot(5)
            self.assertNotIn('private-credential',str(error.exception))
            self.assertEqual(resolve_ipv4('dss.example',5),set())

    def test_network_snapshot_commands_have_timeout_and_no_shell(self):
        values=[json.dumps([interface('eth0','10.1.2.3')]),json.dumps([{'dev':'eth0'}])]
        with patch('dss_configure.lib.driver_host.subprocess.run',side_effect=[subprocess.CompletedProcess([],0,value,'') for value in values]) as run:
            self.assertEqual(network_snapshot(7)[1],'10.1.2.3')
        self.assertEqual(run.call_args_list[0].args[0],['ip','-j','-4','address','show','up'])
        for call in run.call_args_list:
            self.assertEqual(call.kwargs['timeout'],7)
            self.assertNotIn('shell',call.kwargs)
