import unittest,urllib.request
from runtime.acceptance_environment import with_loopback_bypass

class LocalFixtureEnvironmentTests(unittest.TestCase):
 def test_both_proxy_variables_preserve_existing_domains_and_add_all_loopback_hosts(self):
  original={'HTTP_PROXY':'http://proxy.invalid:8080','HTTPS_PROXY':'http://proxy.invalid:8080','NO_PROXY':'example.internal','no_proxy':'other.internal'}
  result=with_loopback_bypass(original)
  self.assertEqual(result['HTTP_PROXY'],original['HTTP_PROXY']);self.assertEqual(result['HTTPS_PROXY'],original['HTTPS_PROXY'])
  self.assertEqual(result['NO_PROXY'],result['no_proxy'])
  for host in ['localhost','127.0.0.1','::1','example.internal','other.internal']:self.assertIn(host,result['NO_PROXY'].split(','))
  self.assertEqual(original['NO_PROXY'],'example.internal')
 def test_http_fixture_hosts_are_actually_bypassed(self):
  result=with_loopback_bypass({'HTTP_PROXY':'http://proxy.invalid:8080'})
  for host in ['localhost:12345','127.0.0.1:12345','[::1]:12345']:
   self.assertTrue(urllib.request.proxy_bypass_environment(host,{'no':result['NO_PROXY']}),host)
