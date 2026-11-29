"""Transport fault injection: supplier calls are deliberately absent."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('usage_reporter',str(Path(__file__).resolve().parents[1]/'sdk/usage_reporter.py'));sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
PAYLOAD={'version':'usage.v1','measurements':[{'metric':'new_resource','unit':'widget','quantity':'000001.000000000000000001'}],'future':{'x':[False,None]}}

class FakeBroker:
 def __init__(self,base,mode):
  self.base=base;self.mode=mode;self.posts=0;self.queries=0;self.records={};self.sock=socket.socket(socket.AF_UNIX);self.sock.bind(str(base/'s'));self.sock.listen(8);self.sock.settimeout(.1);self.stop=False;self.error=None
  self.worker=threading.Thread(target=self.run,daemon=True);self.worker.start()
 def run(self):
  try:
   while not self.stop:
    try:c,_=self.sock.accept()
    except socket.timeout:continue
    except OSError:break
    with c:
     def read(n):
      data=b''
      while len(data)<n:
       part=c.recv(n-len(data))
       if not part:raise EOFError()
       data+=part
      return data
     h=read(77);assert h[:4]==b'USG2';op=h[36:37];rid=h[37:69].decode();n=int.from_bytes(h[69:77],'big');raw=read(n)
     if op==b'R':ack={'ok':True,'sequence':len(self.records)}
     elif op==b'P':
      self.posts+=1;payload=json.loads(raw);self.last_id=rid
      if self.mode=='corrupt':payload=0
      if self.mode!='missing':
       record={'version':2,'report_id':rid,'sequence':len(self.records),'payload':payload};self.records[rid]=record
       fd=os.open(self.base/('report-'+rid+'.json'),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
       with os.fdopen(fd,'w') as f:json.dump(record,f);f.flush();os.fsync(f.fileno())
      if self.mode!='normal':continue
      ack={'ok':True,'sequence':self.records[rid]['sequence']}
     elif op==b'Q':
      self.queries+=1
      if self.mode in ['offline','missing']:continue
      ack={'ok':rid in self.records,'sequence':self.records.get(rid,{}).get('sequence',0)}
     else:raise AssertionError(op)
     try:c.sendall((json.dumps(ack)+'\n').encode())
     except BrokenPipeError:pass
  except BaseException as e:self.error=e
 def close(self):
  self.stop=True;self.worker.join(2);self.sock.close()
  if self.error:raise self.error

class ReceiptTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='ur-');self.base=Path(self.tmp.name);self.base.chmod(0o700);self.broker=None
 def tearDown(self):
  if self.broker:self.broker.close()
  self.tmp.cleanup()
 def reporter(self,mode):
  self.broker=FakeBroker(self.base,mode)
  return sdk.Reporter(self.base/'s','0'*32,timeout=1,receipt_directory=self.base,ticket_directory=self.base/'tickets')
 def test_independent_equal_reports_keep_both_exact_payloads(self):
  r=self.reporter('normal');self.assertEqual(r.ensure_ready(),0)
  self.assertEqual(r.report(PAYLOAD),0);self.assertEqual(r.report(PAYLOAD),1)
  self.assertEqual(self.broker.posts,2);self.assertEqual(len(self.broker.records),2)
  self.assertTrue(all(v['payload']==PAYLOAD for v in self.broker.records.values()))
 def test_lost_ack_queries_original_id_without_resubmission(self):
  r=self.reporter('drop');self.assertEqual(r.report(PAYLOAD),0)
  self.assertEqual(self.broker.posts,1);self.assertEqual(self.broker.queries,1)
 def test_lost_ack_dead_broker_recovers_offline_receipt(self):
  r=self.reporter('offline');self.assertEqual(r.report(PAYLOAD),0);self.assertEqual(self.broker.posts,1)
 def test_missing_receipt_stays_uncertain_until_original_is_available(self):
  r=self.reporter('missing')
  with self.assertRaises(sdk.UsageUncertainError) as caught:r.report(PAYLOAD)
  ticket=Path(caught.exception.ticket);self.assertTrue(ticket.exists());self.assertEqual(self.broker.posts,1)
  with self.assertRaises(sdk.UsageUncertainError):sdk.recover(ticket)
  data=json.loads(ticket.read_text());path=self.base/('report-'+data['report_id']+'.json')
  path.write_text(json.dumps({'version':2,'report_id':data['report_id'],'sequence':7,'payload':PAYLOAD}));path.chmod(0o600)
  self.assertEqual(sdk.recover(ticket),7);self.assertEqual(self.broker.posts,1)
 def test_explicit_recovery_resends_only_original_receipt_never_provider(self):
  r=self.reporter('missing')
  with self.assertRaises(sdk.UsageUncertainError) as caught:r.report(PAYLOAD)
  self.broker.mode='normal'
  self.assertEqual(r.recover(caught.exception.ticket),0)
  self.assertEqual(json.loads(Path(caught.exception.ticket).read_text()).get('confirmed_sequence'),0)
  self.assertEqual(r.recover(caught.exception.ticket),0)
  self.assertEqual(len(self.broker.records),1);self.assertEqual(self.broker.posts,2)
  self.assertEqual(next(iter(self.broker.records.values()))['payload'],PAYLOAD)
 def test_other_reporter_may_retire_a_confirmed_handle_during_ack_query(self):
  r=self.reporter('drop');original=r._send
  def send(operation,receipt_id,payload=b''):
   sequence=original(operation,receipt_id,payload)
   if operation==b'Q':
    self.assertEqual(sdk.recover(r.last_ticket),sequence)
    other=sdk.Reporter(self.base/'s','0'*32,receipt_directory=self.base,ticket_directory=self.base/'tickets')
    self.assertEqual(other.ensure_ready(),1)
    self.assertFalse(Path(r.last_ticket).exists())
   return sequence
  with patch.object(r,'_send',side_effect=send):self.assertEqual(r.report(PAYLOAD),0)
  self.assertEqual(self.broker.posts,1);self.assertEqual(self.broker.queries,1)
  self.assertEqual(next(iter(self.broker.records.values()))['payload'],PAYLOAD)
 def test_explicit_retry_with_lost_ack_releases_confirmed_handle(self):
  r=self.reporter('missing')
  with self.assertRaises(sdk.UsageUncertainError) as caught:r.report(PAYLOAD)
  ticket=Path(caught.exception.ticket);self.broker.mode='drop'
  self.assertEqual(r.recover(ticket),0)
  other=sdk.Reporter(self.base/'s','0'*32,receipt_directory=self.base,ticket_directory=self.base/'tickets')
  self.assertEqual(other.ensure_ready(),1)
  self.assertFalse(ticket.exists())
  self.assertEqual(self.broker.posts,2);self.assertEqual(len(self.broker.records),1)
  self.assertEqual(next(iter(self.broker.records.values()))['payload'],PAYLOAD)
 def test_oversize_is_rejected_before_any_submission(self):
  r=self.reporter('normal');r._limit=1
  with self.assertRaises(sdk.UsageTransportError):r.report(PAYLOAD)
  self.assertEqual(self.broker.posts,0)
 def test_receipt_mismatch_is_never_confirmed(self):
  r=self.reporter('missing')
  with self.assertRaises(sdk.UsageUncertainError) as caught:r.report(PAYLOAD)
  record=json.loads(Path(caught.exception.ticket).read_text());path=self.base/('report-'+record['report_id']+'.json');path.write_text(json.dumps({'version':2,'report_id':record['report_id'],'sequence':0,'payload':None}));path.chmod(0o600)
  with self.assertRaisesRegex(sdk.UsageTransportError,'mismatch'):sdk.recover(caught.exception.ticket)
 def test_confirmation_survives_ticket_cleanup_failure(self):
  r=self.reporter('normal')
  original=Path.unlink
  def cleanup_failure(path,*args,**kwargs):
   if path.suffix=='.json':raise PermissionError('injected confirmed-ticket cleanup failure')
   return original(path,*args,**kwargs)
  with patch.object(Path,'unlink',cleanup_failure):self.assertEqual(r.report(PAYLOAD),0)
  self.assertEqual(sdk.recover(r.last_ticket),0)
 def test_ticket_capacity_rejects_new_send_and_preserves_uncertain_ticket(self):
  r=self.reporter('missing')
  with self.assertRaises(sdk.UsageUncertainError) as caught:r.report(PAYLOAD)
  path=Path(caught.exception.ticket);original=path.read_bytes()
  with patch.object(sdk,'_MAX_TICKET_BYTES',1):
   with self.assertRaises(sdk.UsageTransportError):r.ensure_ready()
   with self.assertRaises(sdk.UsageTransportError):r.report(PAYLOAD)
  self.assertEqual(self.broker.posts,1);self.assertEqual(path.read_bytes(),original)
 def test_query_ack_cannot_confirm_a_different_json_type(self):
  r=self.reporter('corrupt')
  with self.assertRaisesRegex(sdk.UsageTransportError,'mismatch'):r.report(False)
  self.assertEqual(self.broker.posts,1);self.assertTrue(Path(r.last_ticket).exists())
 def test_oversized_recovery_file_is_rejected_before_json_allocation(self):
  path=self.base/'oversized-ticket.json'
  with path.open('wb') as f:f.truncate(4194304+8193)
  path.chmod(0o600)
  with self.assertRaisesRegex(sdk.UsageTransportError,'byte limit'):sdk.recover(path)
  self.assertTrue(path.exists())
 def test_abandoned_presend_temp_is_cleaned_without_touching_receipts(self):
  r=self.reporter('normal');directory=self.base/'tickets';directory.mkdir(mode=0o700)
  (directory/'.prepared-abandoned').write_text('incomplete');(directory/'unresolved.json').write_text('retain')
  self.assertEqual(r.ensure_ready(),0)
  self.assertFalse((directory/'.prepared-abandoned').exists());self.assertEqual((directory/'unresolved.json').read_text(),'retain')
 def test_ticket_directory_symlink_is_rejected_before_send(self):
  r=self.reporter('normal');(self.base/'private').mkdir(mode=0o700);(self.base/'tickets').symlink_to(self.base/'private')
  with self.assertRaises(sdk.UsageTransportError):r.report(PAYLOAD)
  self.assertEqual(self.broker.posts,0)

 def test_non_regular_recovery_ticket_is_rejected_without_blocking(self):
  path=self.base/'fifo-ticket';os.mkfifo(path,0o600)
  with self.assertRaisesRegex(sdk.UsageTransportError,'regular'):sdk.recover(path)
  self.assertTrue(path.exists())

if __name__=='__main__':unittest.main(verbosity=2)
