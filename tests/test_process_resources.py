import subprocess,unittest,json
from unittest.mock import patch
from runtime.process_resources import observe,active_worker

class ResourceObservationTests(unittest.TestCase):
 def result(self,code=0,text=''):return subprocess.CompletedProcess([],code,text,'')
 def test_only_numeric_file_descriptors_are_counted(self):
  with patch('runtime.process_resources.subprocess.run',side_effect=[self.result(text='2048\n'),self.result(text='p1\nfcwd\nftxt\nf0\nf1\nf2\n')]):
   self.assertEqual(observe(1),{'rss_kib':2048,'fds':3})
 def test_failed_missing_and_zero_observations_cannot_become_a_pass(self):
  for ps,fd in [(self.result(1),self.result(text='f0')),(self.result(text='1024'),self.result(1)),(self.result(text='0'),self.result(text='f0')),(self.result(text='1024'),self.result(text='fcwd')),(self.result(text=''),self.result(text='f0'))]:
   with self.subTest(ps=ps,fd=fd),patch('runtime.process_resources.subprocess.run',side_effect=[ps,fd]):
    with self.assertRaises(ValueError):observe(1)
 def test_observation_timeout_is_a_failure(self):
  with patch('runtime.process_resources.subprocess.run',side_effect=subprocess.TimeoutExpired('ps',10)):
   with self.assertRaises(ValueError):observe(1)

 def test_json_snapshot_key_cannot_hide_an_active_pid_observation_failure(self):
  status={0:{'pid':123,'running':True}};worker=next(iter(json.loads(json.dumps(status))))
  self.assertTrue(active_worker(status,worker,123))
  status[0]['running']=False;self.assertFalse(active_worker(status,worker,123))
  status[0]={'pid':124,'running':True};self.assertFalse(active_worker(status,worker,123))
