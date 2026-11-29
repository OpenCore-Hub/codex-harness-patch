"""Local current-binary usage transport and restart acceptance; no model turn."""
from pathlib import Path
import argparse,hashlib,json,shlex,shutil,sys,tomllib
sys.dont_write_bytecode=True
if sys.flags.optimize:raise SystemExit('Python optimization is forbidden')
from app_client import Client
from usage_exact import exact
p=argparse.ArgumentParser();p.add_argument('--binary',required=True);p.add_argument('--home',required=True);p.add_argument('--sdk',required=True);p.add_argument('--expected-sha',required=True);p.add_argument('--out',required=True);a=p.parse_args()
out=Path(a.out).resolve();out.mkdir(parents=True,exist_ok=False);home=Path(a.home).resolve();binary=Path(a.binary);sdk=Path(a.sdk)
reports=[{'version':'usage.v1','measurements':[{'metric':'render_duration','unit':'second','quantity':'0003.00000000000000000001'}],'future':{'raw':[None,False]}},None,[],{'version':'usage.v1','measurements':[{'metric':'render_duration','unit':'second','quantity':'0003.00000000000000000001'}],'future':{'raw':[None,False]}}]
shutil.copyfile(sdk,out/'usage_reporter.py')
producer=out/'producer.py';producer.write_text('import sys,json\nreports='+repr(reports)+'\nif sys.argv[1]=="socket":\n from usage_reporter import Reporter\n r=Reporter.from_env()\n assert r.ensure_ready()==0\n for i,p in enumerate(reports):assert r.report(p)==i\nelse:\n for p in reports:print("CODEX_EXTERNAL_MODEL_USAGE_V1="+json.dumps(p),file=sys.stderr if sys.argv[1]=="stderr" else sys.stdout,flush=True)\n print("CODEX_EXTERNAL_MODEL_USAGE_V2={\\"ignored\\":true}",flush=True)\n')
extra=['-c','notify=[]']
config=home/'config.toml'
if config.is_file():
 for name in tomllib.loads(config.read_text()).get('mcp_servers',{}):extra+=['-c','mcp_servers.'+name+'.enabled=false']
client=None;thread=None
try:
 client=Client(binary,home,out/'live',extra);facts=json.loads((out/'live/binary.json').read_text());assert facts['sha256']==a.expected_sha
 thread=client.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'read-only'})['thread']['id']
 for channel in ['stdout','stderr','socket']:
  client.rpc('thread/shellCommand',{'threadId':thread,'command':shlex.join([sys.executable,'-B',str(producer),channel]),'timeoutMs':30000})
  done=client.wait(lambda v:v.get('method')=='turn/completed',timeout=60);assert done['params']['turn']['status']=='completed'
 def read_calls():
  items=[];cursor=None
  while True:
   page=client.rpc('thread/items/list',{'threadId':thread,'limit':2,**({'cursor':cursor} if cursor else {})});items.extend(v['item'] for v in page['data']);cursor=page.get('nextCursor')
   if not cursor:break
  calls=[v for v in items if v['type']=='commandExecution'];assert len(calls)==3
  assert all(v['exitCode']==0 and exact(v['usage'],reports) for v in calls),calls
  return calls
 calls=read_calls()
 for call in calls:
  events=[v['params']['item'] for v in client.pending if v.get('method')=='item/completed' and v.get('params',{}).get('item',{}).get('id')==call['id']];assert len(events)==1 and exact(events[0]['usage'],reports)
 (out/'completed-items.json').write_text(json.dumps(calls,indent=2));client.close();client=None
 client=Client(binary,home,out/'restarted',extra);assert json.loads((out/'restarted/binary.json').read_text())['sha256']==a.expected_sha;client.rpc('thread/resume',{'threadId':thread,'excludeTurns':True});restored=read_calls();assert [v['id'] for v in restored]==[v['id'] for v in calls]
 saved=list((home/'sessions').rglob('*'+thread+'*.jsonl'));assert len(saved)==1;shutil.copyfile(saved[0],out/'saved-rollout.jsonl')
 result={'passed':True,'actual_binary_sha256':a.expected_sha,'requested_entry':str(binary),'actual_executable':facts['path'],'helper_sha256':hashlib.file_digest(Path(facts['path']).with_name('codex-code-mode-host').open('rb'),'sha256').hexdigest(),'sdk_sha256':hashlib.file_digest(sdk.open('rb'),'sha256').hexdigest(),'thread':thread,'channels':['stdout','stderr','socket'],'sandbox':'read-only','reports':reports,'completed_history_restart_exact':True,'v2_marker_ignored':True,'quantity_strings_unchanged':True,'metered_provider_generations':0}
 (out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
finally:
 if client:client.close()
