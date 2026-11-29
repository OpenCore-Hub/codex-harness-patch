"""Exercise actual app-server shell output capture; no model turns or providers."""
from pathlib import Path
import argparse,hashlib,json,shlex,sys
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from usage_exact import exact
from app_client import Client
p=argparse.ArgumentParser();p.add_argument('--binary',type=Path,required=True);p.add_argument('--sdk',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();out=a.out.resolve();out.mkdir(exist_ok=False);home=out/'home';home.mkdir()
producer=out/'producer.py';producer.write_text('''import json,sys,os,tempfile
sys.dont_write_bytecode=True
channel=sys.argv[1]
if channel=='socket':
 sys.path.insert(0,sys.argv[2]);from usage_reporter import Reporter
 tempfile.tempdir=sys.argv[3];r=Reporter.from_env();r.ensure_ready()
for i in range(3):
 v={'version':'usage.v1','measurements':[{'metric':str(i),'unit':'秒','quantity':'0001.00000000000000001'}],'future':[None,False]}
 if channel=='socket':assert r.report(v)==i
 else:
  raw=('CODEX_EXTERNAL_MODEL_USAGE_V1='+json.dumps(v,ensure_ascii=False)+('\\r\\n' if i<2 else '')).encode()
  fd=2 if channel=='stderr' else 1
  if i==1:
   for byte in raw:os.write(fd,bytes([byte]))
  else:os.write(fd,raw)
 if i<2:print('x'*1300000,file=sys.stderr if channel=='stderr' else sys.stdout,flush=True)
''')
expected=[{'version':'usage.v1','measurements':[{'metric':str(i),'unit':'秒','quantity':'0001.00000000000000001'}],'future':[None,False]} for i in range(3)]
client=None;results=[]
try:
 client=Client(a.binary.resolve(),home,out/'first',['-c','notify=[]']);thread=client.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'read-only'})['thread']['id']
 for channel in ['stdout','stderr','socket']:
  client.rpc('thread/shellCommand',{'threadId':thread,'command':shlex.join([sys.executable,'-B',str(producer),channel,str(a.sdk.resolve().parent),str(home)]),'timeoutMs':30000});client.wait(lambda v:v.get('method')=='turn/completed',timeout=60)
  call=next(v['params']['item'] for v in reversed(client.pending) if v.get('method')=='item/completed' and v.get('params',{}).get('item',{}).get('type')=='commandExecution')
  page=client.rpc('thread/items/list',{'threadId':thread,'limit':2,'sortDirection':'desc'});saved=next(v['item'] for v in page['data'] if v['item']['id']==call['id'])
  results.append({'channel':channel,'id':call['id'],'exit_code':call['exitCode'],'usage':call.get('usage'),'history_exact':exact(saved.get('usage'),call.get('usage')),'expected':expected})
 client.close();client=None
 client=Client(a.binary.resolve(),home,out/'restarted',['-c','notify=[]']);client.rpc('thread/resume',{'threadId':thread,'excludeTurns':True});page=client.rpc('thread/items/list',{'threadId':thread,'limit':20})
 for row in results:
  saved=next(v['item'] for v in page['data'] if v['item']['id']==row['id']);row['restart_exact']=exact(saved.get('usage'),row['usage']);row['passed']=exact(row['usage'],expected) and row['exit_code']==0 and row['history_exact'] and row['restart_exact']
 result={'passed':all(v['passed'] for v in results),'binary_sha256':hashlib.file_digest(a.binary.open('rb'),'sha256').hexdigest(),'sdk_sha256':hashlib.file_digest(a.sdk.open('rb'),'sha256').hexdigest(),'provider_requests':0,'model_turns':0,'results':results};(out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':result['passed'],'reports':[{'channel':v['channel'],'observed':len(v['usage'] or []),'expected':3} for v in results]}));raise SystemExit(0 if result['passed'] else 1)
finally:
 if client:client.close()
