from pathlib import Path
import importlib.util,json,tempfile,unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('candidate_sdk',str(Path(__file__).resolve().parents[1]/'sdk/usage_reporter.py'));sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
class ConfirmedCapacityTests(unittest.TestCase):
 def test_all_confirmed_tickets_cannot_block_new_admission(self):
  with tempfile.TemporaryDirectory(prefix='usage-tickets-') as name:
   root=Path(name);tickets=root/'tickets';tickets.mkdir(mode=0o700);receipts=root/'receipts';receipts.mkdir(mode=0o700)
   payload={'version':'usage.v1','measurements':[{'metric':'custom','unit':'item','quantity':'0001.00000000000000001'}]}
   for i in range(1023):
    rid=format(i,'032x');ticket=tickets/(rid+'.json');receipt=receipts/('report-'+rid+'.json')
    ticket.write_text(json.dumps({'version':2,'report_id':rid,'receipt_directory':str(receipts),'payload':payload}));ticket.chmod(0o600)
    receipt.write_text(json.dumps({'version':2,'report_id':rid,'sequence':i,'payload':payload}));receipt.chmod(0o600)
    self.assertEqual(sdk.recover(ticket),i)
   uncertain=tickets/('f'*32+'.json');uncertain.write_text(json.dumps({'version':2,'report_id':'f'*32,'receipt_directory':str(receipts),'payload':payload}));uncertain.chmod(0o600);unchanged=uncertain.read_bytes()
   r=sdk.Reporter(root/'s','0'*32,receipt_directory=receipts,ticket_directory=tickets)
   with patch.object(r,'_send',return_value=0) as send:
    self.assertEqual(r.ensure_ready(),0);send.assert_called_once_with(b'R','0'*32)
   self.assertEqual(list(tickets.glob('*.json')),[uncertain]);self.assertEqual(uncertain.read_bytes(),unchanged)
   self.assertEqual(len(list(receipts.glob('report-*.json'))),1023)
 def test_inflight_receipt_without_explicit_confirmation_is_not_collected(self):
  with tempfile.TemporaryDirectory(prefix='usage-inflight-') as name:
   root=Path(name);tickets=root/'tickets';tickets.mkdir(mode=0o700);receipts=root/'receipts';receipts.mkdir(mode=0o700)
   rid='a'*32;ticket=tickets/(rid+'.json');payload={'version':'usage.v1','quantity':'0001.000'}
   ticket.write_text(json.dumps({'version':2,'report_id':rid,'receipt_directory':str(receipts),'payload':payload}));ticket.chmod(0o600)
   receipt=receipts/('report-'+rid+'.json');receipt.write_text(json.dumps({'version':2,'report_id':rid,'sequence':0,'payload':payload}));receipt.chmod(0o600)
   original=ticket.read_bytes();r=sdk.Reporter(root/'s','0'*32,receipt_directory=receipts,ticket_directory=tickets)
   with patch.object(r,'_send',return_value=0):self.assertEqual(r.ensure_ready(),0)
   self.assertEqual(ticket.read_bytes(),original)
 def test_confirmation_flag_cannot_hide_payload_conflict(self):
  with tempfile.TemporaryDirectory(prefix='usage-conflict-') as name:
   root=Path(name);tickets=root/'tickets';tickets.mkdir(mode=0o700);receipts=root/'receipts';receipts.mkdir(mode=0o700)
   rid='b'*32;ticket=tickets/(rid+'.json');ticket.write_text(json.dumps({'version':2,'report_id':rid,'receipt_directory':str(receipts),'payload':False,'confirmed_sequence':0}));ticket.chmod(0o600)
   receipt=receipts/('report-'+rid+'.json');receipt.write_text(json.dumps({'version':2,'report_id':rid,'sequence':0,'payload':0}));receipt.chmod(0o600)
   r=sdk.Reporter(root/'s','0'*32,receipt_directory=receipts,ticket_directory=tickets)
   with patch.object(r,'_send',return_value=0):self.assertEqual(r.ensure_ready(),0)
   self.assertTrue(ticket.exists());self.assertIs(json.loads(ticket.read_text())['payload'],False)
 def test_previously_confirmed_ticket_remains_resolved_after_native_expiry(self):
  with tempfile.TemporaryDirectory(prefix='usage-expiry-') as name:
   root=Path(name);tickets=root/'tickets';tickets.mkdir(mode=0o700);receipts=root/'receipts';receipts.mkdir(mode=0o700)
   rid='c'*32;ticket=tickets/(rid+'.json');payload={'version':'usage.v1','measurements':[{'metric':'custom','unit':'frame','quantity':'0001.00000000000000001'}]}
   ticket.write_text(json.dumps({'version':2,'report_id':rid,'receipt_directory':str(receipts),'payload':payload}));ticket.chmod(0o600)
   receipt=receipts/('report-'+rid+'.json');receipt.write_text(json.dumps({'version':2,'report_id':rid,'sequence':7,'payload':payload}));receipt.chmod(0o600)
   self.assertEqual(sdk.recover(ticket),7);receipt.unlink()
   self.assertEqual(sdk.recover(ticket),7)
   r=sdk.Reporter(root/'s','0'*32,receipt_directory=receipts,ticket_directory=tickets)
   with patch.object(r,'_send',return_value=0):self.assertEqual(r.ensure_ready(),0)
   self.assertFalse(ticket.exists())
 def test_expired_confirmation_is_bound_to_payload_and_sequence(self):
  with tempfile.TemporaryDirectory(prefix='usage-expired-integrity-') as name:
   root=Path(name);tickets=root/'tickets';tickets.mkdir(mode=0o700);receipts=root/'receipts';receipts.mkdir(mode=0o700)
   rid='d'*32;ticket=tickets/(rid+'.json');payload={'version':'usage.v1','quantity':'0001.000'}
   ticket.write_text(json.dumps({'version':2,'report_id':rid,'receipt_directory':str(receipts),'payload':payload}));ticket.chmod(0o600)
   receipt=receipts/('report-'+rid+'.json');receipt.write_text(json.dumps({'version':2,'report_id':rid,'sequence':7,'payload':payload}));receipt.chmod(0o600)
   self.assertEqual(sdk.recover(ticket),7);original=json.loads(ticket.read_text());receipt.unlink()
   for field,value in [('confirmed_sequence',8),('payload',{'version':'usage.v1','quantity':'1'})]:
    with self.subTest(field=field):
     record=original|{field:value};ticket.write_text(json.dumps(record))
     with self.assertRaises(sdk.UsageUncertainError):sdk.recover(ticket)
     r=sdk.Reporter(root/'s','0'*32,receipt_directory=receipts,ticket_directory=tickets)
     with patch.object(r,'_send',return_value=0):self.assertEqual(r.ensure_ready(),0)
     self.assertTrue(ticket.exists())
if __name__=='__main__':unittest.main()
