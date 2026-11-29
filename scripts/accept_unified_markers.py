"""Drive real exec_command with a loopback Responses fixture; no paid models."""
from pathlib import Path
import argparse,hashlib,http.server,json,shlex,sys,threading,uuid
sys.dont_write_bytecode=True
w=Path(__file__).resolve().parents[1];sys.path.insert(0,str(w/'runtime'));from app_client import Client
p=argparse.ArgumentParser();p.add_argument('--binary',type=Path,required=True);p.add_argument('--sdk',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();out=a.out.resolve();out.mkdir(exist_ok=False)
# Same real producer used by the red/green shell probe, never captured responses.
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
state={'command':None,'phase':0,'requests':[]};mutex=threading.Lock()
class Handler(http.server.BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_POST(self):
  body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
  with mutex:
   state['requests'].append({'path':self.path,'body':body});phase=state['phase'];state['phase']+=1;command=state['command']
  rid='resp_'+uuid.uuid4().hex
  events=[{'type':'response.created','response':{'id':rid}}]
  if phase==0:events.append({'type':'response.output_item.done','item':{'type':'function_call','call_id':'call_'+uuid.uuid4().hex,'name':'exec_command','arguments':json.dumps(command)}})
  else:events.append({'type':'response.output_item.done','item':{'type':'message','role':'assistant','id':'msg_'+uuid.uuid4().hex,'content':[{'type':'output_text','text':'Local fixture complete.'}]}})
  events.append({'type':'response.completed','response':{'id':rid,'usage':{'input_tokens':1,'output_tokens':1,'total_tokens':2}}})
  data=''.join('event: '+v['type']+'\ndata: '+json.dumps(v)+'\n\n' for v in events).encode();self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);host=threading.Thread(target=server.serve_forever,daemon=True);host.start();url=f'http://127.0.0.1:{server.server_port}/v1'
profile='(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:'+str(server.server_port)+'"))'
client_source=(w/'runtime/app_client.py').read_text().replace("subprocess.Popen([str(binary),'app-server'", "subprocess.Popen(['/usr/bin/sandbox-exec','-p',"+repr(profile)+",str(binary),'app-server'")
namespace={};exec(compile(client_source,'loopback_only_app_client.py','exec'),namespace);Client=namespace['Client'];(out/'app-client-executed.py').write_text(client_source)
expected=[{'version':'usage.v1','measurements':[{'metric':str(i),'unit':'秒','quantity':'0001.00000000000000001'}],'future':[None,False]} for i in range(3)]
results=[];c=None
try:
 for snapshot in [False,True]:
  home=out/('snapshot-'+str(snapshot).lower());home.mkdir()
  extra=['-c','notify=[]','-c','model_provider="mock"','-c','model_providers.mock.name="Loopback fixture"','-c','model_providers.mock.base_url='+json.dumps(url),'-c','model_providers.mock.wire_api="responses"','-c','model_providers.mock.supports_websockets=false','-c','model_providers.mock.requires_openai_auth=false','-c','features.shell_snapshot='+str(snapshot).lower()]
  c=Client(a.binary.resolve(),home,out/('host-'+str(snapshot)),extra);thread=c.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'danger-full-access'})['thread']['id']
  saved=[]
  for tty in [False,True]:
   for channel in ['stdout','stderr','socket']:
    command={'cmd':shlex.join([sys.executable,'-B',str(producer),channel,str(a.sdk.resolve().parent),str(home)]),'yield_time_ms':30000,'max_output_tokens':256,'tty':tty}
    with mutex:state['command']=command;state['phase']=0
    turn=c.rpc('turn/start',{'threadId':thread,'input':[{'type':'text','text':'Execute the local regression once.'}]})['turn']['id'];done=c.wait(lambda v:v.get('method')=='turn/completed' and v['params']['turn']['id']==turn,timeout=120)
    # Unified process finalization can notify after turn/completed. Await the
    # exact turn's terminal command event, never a pending item from another turn.
    terminal=c.wait(lambda v:v.get('method')=='item/completed' and v.get('params',{}).get('turnId')==turn and v.get('params',{}).get('item',{}).get('type')=='commandExecution',timeout=120);item=terminal['params']['item']
    row={'snapshot_enabled':snapshot,'tty':tty,'channel':channel,'turn_status':done['params']['turn']['status'],'item':item,'passed':item is not None and item.get('exitCode')==0 and item.get('usage')==expected and done['params']['turn']['status']=='completed'};results.append(row)
    if item:saved.append(item)
    c.pending.clear()
  c.close();c=None;c=Client(a.binary.resolve(),home,out/('restart-'+str(snapshot)),extra);c.rpc('thread/resume',{'threadId':thread,'excludeTurns':True});page=c.rpc('thread/items/list',{'threadId':thread,'limit':100});history={v['item']['id']:v['item'] for v in page['data']}
  for item in saved:assert history[item['id']].get('usage')==item.get('usage')
  c.close();c=None
 result={'passed':len(results)==12 and all(v['passed'] for v in results),'binary_sha256':hashlib.file_digest(a.binary.open('rb'),'sha256').hexdigest(),'sdk_sha256':hashlib.file_digest(a.sdk.open('rb'),'sha256').hexdigest(),'real_model_calls':0,'network_egress':'only the exact loopback fixture port allowed','provider_generation_requests':0,'loopback_fixture_requests':len(state['requests']),'history_restart_exact':True,'expected':expected,'results':results};(out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');(out/'fixture-requests.json').write_text(json.dumps(state['requests'],ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':result['passed'],'cases':[{'snapshot':v['snapshot_enabled'],'tty':v['tty'],'channel':v['channel'],'observed_reports':len((v['item'] or {}).get('usage') or []),'passed':v['passed']} for v in results]}));raise SystemExit(0 if result['passed'] else 1)
finally:
 if c:c.close()
 server.shutdown();server.server_close();host.join()
