"""Managed cloud credentials are per-execution config, validated and merged."""
from tests import ROOT
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock

from dss_configure import cli as dss_configure
from dss_configure.lib.config import Config, ConfigureError
from dss_configure.tasks.runtime_configs import load_runtime_definitions, merge_runtime, configure_runtime
from tests.test_runtime_configs import FakeClient



class SparkCredentialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bundle = load_runtime_definitions('spark', ROOT / 'examples/spark')
        self.credentials = self.bundle['executionConfigs'][0]['cloudCredentialsSettings']
        # This feature's tests do not request driver host discovery.
        self.bundle['executionConfigs'][0]['conf'] = []

    def test_example_matches_aws_any_connection_export(self):
        self.assertTrue(self.credentials['enabled'])
        self.assertEqual(self.credentials['aws'], {'mode':'ANY_MATCH','connections':[],'provideGlueClientCredential':True})
        self.assertEqual(self.credentials['azure']['mode'], 'NONE')
        self.assertEqual(self.credentials['gcp']['mode'], 'NONE')

    def test_invalid_structures_fail_while_loading_before_api(self):
        folder = self.root/'execution-configs'
        folder.mkdir()
        invalid = [{'enabled':'true'}, {'aws':[]}, {'aws':{'mode':True}}, {'aws':{'mode':''}},
                   {'aws':{'connections':'my-s3'}}, {'aws':{'connections':[1]}}, {'aws':{'connections':['']}},
                   {'aws':{'provideGlueClientCredential':'true'}}, {'azure':{'connections':None}},
                   {'gcp':{'provideGlueClientCredential':1}}]
        for credentials in invalid:
            with self.subTest(credentials=credentials):
                body = deepcopy(self.bundle['executionConfigs'][0])
                body['cloudCredentialsSettings'] = credentials
                (folder/'test.json').write_text(json.dumps(body))
                with self.assertRaises(ConfigureError):
                    load_runtime_definitions('spark', self.root)

    def test_partial_updates_preserve_provider_fields_and_other_configs(self):
        current = merge_runtime({}, self.bundle, 'spark')
        current['executionConfigs'][0]['cloudCredentialsSettings']['aws']['siteSpecific'] = 'keep'
        current['executionConfigs'].append({'name':'other','cloudCredentialsSettings':{'enabled':False}})
        self.bundle['executionConfigs'][0]['cloudCredentialsSettings'] = {'aws':{'provideGlueClientCredential':False}}
        result = merge_runtime(current,self.bundle,'spark')
        credentials = result['executionConfigs'][0]['cloudCredentialsSettings']
        self.assertEqual(credentials['aws']['mode'],'ANY_MATCH')
        self.assertEqual(credentials['aws']['siteSpecific'],'keep')
        self.assertFalse(credentials['aws']['provideGlueClientCredential'])
        self.assertEqual(result['executionConfigs'][-1], current['executionConfigs'][-1])

    def test_disabling_and_connection_lists_round_trip_through_api(self):
        client = FakeClient()
        config = Config(self.root)
        log = MagicMock()
        result = configure_runtime(client,config,'spark',self.bundle,log)
        self.assertEqual(result['status'],'configured')
        stored = client.raw['sparkSettings']['executionConfigs'][0]['cloudCredentialsSettings']
        self.assertEqual(stored,self.credentials)
        self.bundle['executionConfigs'][0]['cloudCredentialsSettings'] = {'enabled':False,'aws':{'mode':'NONE','connections':[]}}
        configure_runtime(client,config,'spark',self.bundle,log)
        stored = client.raw['sparkSettings']['executionConfigs'][0]['cloudCredentialsSettings']
        self.assertFalse(stored['enabled'])
        self.assertEqual(stored['aws']['mode'],'NONE')
        self.assertTrue(stored['aws']['provideGlueClientCredential'])
        self.assertNotIn('ANY_MATCH',repr(log.record.call_args_list))

    def test_explicit_connection_selection_replaces_prior_list(self):
        current = merge_runtime({},self.bundle,'spark')
        current['executionConfigs'][0]['cloudCredentialsSettings']['aws']['connections']=['old']
        result=merge_runtime(current,self.bundle,'spark')
        self.assertEqual(result['executionConfigs'][0]['cloudCredentialsSettings']['aws']['connections'],[])

    def test_final_merged_credentials_validate_before_save(self):
        current = merge_runtime({},self.bundle,'spark')
        current['executionConfigs'][0]['cloudCredentialsSettings']['aws']['connections']='invalid-credential-value'
        self.bundle['executionConfigs'][0]['cloudCredentialsSettings']={'enabled':True}
        client=FakeClient({'sparkSettings':current})
        with self.assertRaises(ConfigureError) as error:
            configure_runtime(client,Config(self.root),'spark',self.bundle,MagicMock())
        self.assertNotIn('invalid-credential-value',str(error.exception))
        self.assertEqual(client.saves,0)
