"""Actual host SIGKILL after durable submission with an unread ACK; no model call."""
from pathlib import Path
import argparse,hashlib,importlib.util,json,shlex,shutil,sys,tempfile,time
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'runtime'))
from app_client import Client
_client_source=(BASE/'runtime/app_client.py').read_text().replace("subprocess.Popen([str(binary),'app-server'", "subprocess.Popen(['/usr/bin/sandbox-exec','-p','(version 1)(allow default)(deny network-outbound (remote ip \"*:*\"))',str(binary),'app-server'")
_client_namespace={};exec(compile(_client_source,'native_egress_blocked_app_client.py','exec'),_client_namespace);Client=_client_namespace['Client']
p=argparse.ArgumentParser();p.add_argument('--binary',type=Path,required=True);p.add_argument('--sdk',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--login-home',type=Path,default=Path.home()/'.codex');a=p.parse_args();binary=a.binary.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
home=Path(tempfile.mkdtemp(prefix='codex-r3-crash-',dir='/private/tmp'));home.chmod(0o700);(home/'config.toml').write_text('')
reports=[{'version':'usage.v1','measurements':[{'metric':'render_duration','unit':'second','quantity':'0003.00000000000000000001'}],'vendor':{'unchanged':[None,False]}},None,{'version':'usage.v1','measurements':[{'metric':'render_duration','unit':'second','quantity':'0003.00000000000000000001'}],'vendor':{'unchanged':[None,False]}}]
shutil.copyfile(a.sdk,out/'usage_reporter.py');flag=out/'durable-unread-ack.json';producer=out/'producer.py'
producer.write_text('''from usage_reporter import Reporter,_recover_receipt
from pathlib import Path
import json,os,socket,struct,sys,time
reports='''+repr(reports)+'''
class FaultReporter(Reporter):
 def _send(self,op,rid,payload=b''):
  if op!=b'P' or self.sent<2:
   result=super()._send(op,rid,payload)
   if op==b'P':self.sent+=1
   return result
  with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
   s.connect(self._path)
   s.sendall(b'USG2'+self._token+op+rid.encode()+struct.pack('>Q',len(payload))+payload)
   # Never read this report's ACK. Confirm only that the native journal exists;
   # the controller will kill the host before this SDK call can return.
   receipt=Path(self._receipts)/('report-'+rid+'.json')
   deadline=time.monotonic()+30
   while not receipt.exists():
    if time.monotonic()>deadline:raise RuntimeError('Native receipt missing')
    time.sleep(.01)
   assert _recover_receipt(self.last_ticket)==2
   assert 'confirmed_sequence' not in json.loads(Path(self.last_ticket).read_text())
   target=Path(sys.argv[1]);tmp=target.with_suffix('.tmp')
   with tmp.open('w') as f:json.dump({'ticket':self.last_ticket,'receipt':str(receipt),'reports':reports},f);f.flush();os.fsync(f.fileno())
   os.replace(tmp,target)
   while True:
    try:os.kill(int(sys.argv[2]),0)
    except ProcessLookupError:os._exit(19)
    time.sleep(.05)
r=FaultReporter.from_env();r._tickets=str(Path(sys.argv[1]).parent/'private-tickets');r.sent=0;assert r.ensure_ready()==0
for i,p in enumerate(reports):assert r.report(p)==i
raise AssertionError('Uncertain report unexpectedly returned before host termination')
''')
client=None
try:
 client=Client(binary,home,out/'before',['-c','notify=[]']);thread=client.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'danger-full-access'})['thread']['id']
 client.rpc('thread/shellCommand',{'threadId':thread,'command':shlex.join([sys.executable,'-B',str(producer),str(flag),str(client.process.pid)]),'timeoutMs':120000})
 deadline=time.monotonic()+40
 while not flag.exists():
  if time.monotonic()>deadline:raise RuntimeError('Native journal was not confirmed before SIGKILL')
  time.sleep(.05)
 original=json.loads(flag.read_text());assert original['reports']==reports
 ticket=Path(original['ticket']);receipt=Path(original['receipt']);shutil.copyfile(ticket,out/'prepared-ticket.json');shutil.copyfile(receipt,out/'native-receipt.json')
 client.close(kill=True);client=None
 spec=importlib.util.spec_from_file_location('recovery_sdk',out/'usage_reporter.py');sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
 assert sdk.recover(ticket)==2
 item_id=None
 for restart in (1,2):
  client=Client(binary,home,out/f'restart-{restart}',['-c','notify=[]']);client.rpc('thread/resume',{'threadId':thread,'excludeTurns':True});items=[];cursor=None
  while True:
   page=client.rpc('thread/items/list',{'threadId':thread,'limit':2,**({'cursor':cursor} if cursor else {})});items.extend(v['item'] for v in page['data']);cursor=page.get('nextCursor')
   if not cursor:break
  calls=[v for v in items if v['type']=='commandExecution'];assert len(calls)==1,calls;item=calls[0]
  assert item['usage']==reports and item['status']=='failed',item
  if item_id is not None:assert item['id']==item_id
  item_id=item['id'];assert sdk.recover(ticket)==2
  (out/f'recovered-{restart}.json').write_text(json.dumps(item,indent=2));client.close();client=None
 saved=list((home/'sessions').rglob('*'+thread+'*.jsonl'));assert len(saved)==1;shutil.copyfile(saved[0],out/'saved-rollout.jsonl')
 result={'passed':True,'binary_sha256':hashlib.file_digest(binary.open('rb'),'sha256').hexdigest(),'sdk_sha256':hashlib.file_digest(a.sdk.open('rb'),'sha256').hexdigest(),'thread':thread,'item_id':item_id,'sigkill_with_unread_ack':True,'uncertain_receipt_recovered_after_both_restarts':True,'recovered_failed_item_with_exact_reports':True,'duplicate_and_null_retained':True,'metered_provider_generations':0}
 (out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));ticket.unlink(missing_ok=True)
finally:
 if client:client.close(kill=True)
 shutil.rmtree(home)
