"""No-model native completion under spool pressure must retain its exact history."""
from pathlib import Path
import argparse,hashlib,json,shlex,shutil,sys,tempfile,time
if sys.flags.optimize:raise SystemExit('Python optimization is forbidden')
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'runtime'))
from app_client import Client
_client_source=(BASE/'runtime/app_client.py').read_text().replace("subprocess.Popen([str(binary),'app-server'", "subprocess.Popen(['/usr/bin/sandbox-exec','-p','(version 1)(allow default)(deny network-outbound (remote ip \"*:*\"))',str(binary),'app-server'")
_client_namespace={};exec(compile(_client_source,'native_egress_blocked_app_client.py','exec'),_client_namespace);Client=_client_namespace['Client']
p=argparse.ArgumentParser();p.add_argument('--binary',type=Path,required=True);p.add_argument('--sdk',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
home=Path(tempfile.mkdtemp(prefix='codex-r3-quota-',dir='/private/tmp'));home.chmod(0o700);(home/'config.toml').write_text('');(home/'usage-limits.json').write_text(json.dumps({'max_spool_bytes':16777216}))
shutil.copyfile(a.sdk,out/'usage_reporter.py');payload={'version':'usage.v1','measurements':[{'metric':'arbitrary','unit':'future_unit','quantity':'0003.00000000000000000001'}],'unknown':[None,False]};producer=out/'producer.py'
producer.write_text('''from pathlib import Path
from usage_reporter import Reporter
r=Reporter.from_env();r._tickets=str(Path(__file__).parent/'private-tickets');assert r.ensure_ready()==0
payload='''+repr(payload)+'''
assert r.report(payload)==0
assert r.report(payload)==1
root=Path(r._receipts).parents[1]
current=sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
filler=root/'quota-fixture'
with filler.open('wb') as f:f.truncate(16777216-current-2048)
print('Q'*8192,flush=True)
''')
client=None
try:
 client=Client(a.binary,home,out/'before',['-c','notify=[]']);thread=client.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'danger-full-access'})['thread']['id']
 client.rpc('thread/shellCommand',{'threadId':thread,'command':shlex.join([sys.executable,'-B',str(producer)]),'timeoutMs':30000})
 done=client.wait(lambda v:v.get('method')=='turn/completed',timeout=60);assert done['params']['turn']['status']=='completed',done
 def calls():
  rows=client.rpc('thread/items/list',{'threadId':thread,'limit':100})['data'];items=[r['item'] for r in rows if r['item']['type']=='commandExecution'];assert len(items)==1;return items[0]
 before=calls();assert before['exitCode']==0 and before['status']=='completed' and before['usage']==[payload,payload],before
 events=[v for v in client.pending if v.get('method')=='error' or v.get('method')=='warning' or 'checkpoint failed' in json.dumps(v)]
 (out/'pressure-events.json').write_text(json.dumps(events,indent=2));assert any('checkpoint failed' in json.dumps(v) for v in events),'Quota rejection was not exercised'
 (out/'completed.json').write_text(json.dumps(before,indent=2))
 receipt_dirs={p.parent for p in (home/'usage-spool').rglob('report-*.json')};assert len(receipt_dirs)==1;receipt_dir=next(iter(receipt_dirs))
 assert (receipt_dir/'origin.json').is_file() and not (receipt_dir/'completion.json').exists() and not (receipt_dir/'closed.json').exists()
 (home/'usage-spool/quota-fixture').unlink();client.close();client=None
 for restart in (1,2):
  client=Client(a.binary,home,out/f'restart-{restart}',['-c','notify=[]']);client.rpc('thread/resume',{'threadId':thread,'excludeTurns':True})
  deadline=time.monotonic()+30
  while not (receipt_dir/'closed.json').exists():
   assert time.monotonic()<deadline,'Committed journal cleanup did not run';time.sleep(.05)
  assert not (receipt_dir/'origin.json').exists() and not (receipt_dir/'completion.json').exists()
  after=calls();(out/f'restored-{restart}.json').write_text(json.dumps(after,indent=2))
  assert after==before,after
  client.close();client=None
 saved_receipts=out/'closed-receipts';saved_receipts.mkdir()
 for file in receipt_dir.iterdir():
  if file.is_file():shutil.copyfile(file,saved_receipts/file.name)
 receipts=[json.loads(p.read_text()) for p in saved_receipts.glob('report-*.json')];assert len(receipts)==2 and sorted(p['sequence'] for p in receipts)==[0,1] and all(p['payload']==payload for p in receipts)
 saved=list((home/'sessions').rglob('*'+thread+'*.jsonl'));assert len(saved)==1;shutil.copyfile(saved[0],out/'saved-rollout.jsonl')
 result={'passed':True,'binary_sha256':hashlib.file_digest(a.binary.open('rb'),'sha256').hexdigest(),'sdk_sha256':hashlib.file_digest(a.sdk.open('rb'),'sha256').hexdigest(),'checkpoint_capacity_rejected':True,'completed_status_usage_and_quantities_preserved_after_two_restarts':True,'full_completed_item_preserved_after_two_restarts':True,'committed_journal_cleanup_confirmed':True,'provider_generations':0}
 (out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
finally:
 if client:client.close(kill=True)
 shutil.rmtree(home)
