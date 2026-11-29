import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from acceptance_client import Client

class AcceptanceClientTests(unittest.TestCase):
 def test_explicit_native_launch_prefix_denies_ip_egress(self):
  with patch('acceptance_client.NativeClient.__init__',return_value=None) as native:
   Client('native','home','out')
  prefix=native.call_args.kwargs['launch_prefix'];self.assertEqual(prefix[:2],['/usr/bin/sandbox-exec','-p']);self.assertIn('(deny network-outbound (remote ip "*:*"))',prefix[2]);self.assertNotIn('allow network-outbound',prefix[2])
 def test_fixture_allows_only_bound_loopback_port(self):
  with patch('acceptance_client.NativeClient.__init__',return_value=None) as native:Client('native','home','out',loopback_port=12345)
  self.assertIn('(allow network-outbound (remote ip "localhost:12345"))',native.call_args.kwargs['launch_prefix'][2])
  for port in [0,65536,'*']:
   with self.subTest(port=port),self.assertRaises(ValueError):Client('native','home','out',loopback_port=port)
