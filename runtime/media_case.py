"""One current-contract OpenRouter generation through MCP or a dynamic tool."""
from pathlib import Path
import argparse,json,os,shutil,subprocess,sys,tempfile,time
sys.dont_write_bytecode=True
if sys.flags.optimize:raise SystemExit('Python optimization is forbidden')
from app_client import Client
p=argparse.ArgumentParser();p.add_argument('--binary',required=True);p.add_argument('--output',required=True);p.add_argument('--case',required=True,choices=['image-mcp','image-dynamic','video-mcp','video-dynamic']);p.add_argument('--credential-file',required=True);p.add_argument('--first-frame');p.add_argument('--codex-home',required=True);p.add_argument('--harness-model',required=True);p.add_argument('--proxy',required=True);p.add_argument('--ca',required=True);a=p.parse_args()
out=Path(a.output);out.mkdir(exist_ok=False);scripts=Path(__file__).parent;kind,transport=a.case.split('-');marker=os.environ['CODEX_MAINT_MARKER']
body=({'model':'black-forest-labs/flux.2-klein-4b','prompt':'One orange ball on a pale gray tabletop. No lettering. '+marker,'aspect_ratio':'16:9','output_format':'png','response_format':'b64_json','n':1,'provider':{'order':['black-forest-labs'],'allow_fallbacks':False}} if kind=='image' else {'model':'tbc/mischief-1','prompt':'The orange ball rolls gently. Static camera. No lettering. '+marker,'duration':3,'resolution':'480p','aspect_ratio':'16:9','generate_audio':False,'provider':{'allow_fallbacks':False}})
cfg={'output':str(out/'provider'),'sdk':str(scripts),'credential_file':a.credential_file,'ca':a.ca,'proxy':a.proxy,'transport':'content','kind':kind,'endpoint':'https://openrouter.ai/api/v1/'+('images' if kind=='image' else 'videos'),'request':body,'requests':1}
if a.first_frame:cfg['first_frame']=a.first_frame
(out/'config.json').write_text(json.dumps(cfg,indent=2))
home=Path(tempfile.mkdtemp(prefix='codex-current-media-'));home.chmod(0o700);shutil.copyfile(Path(a.codex_home)/'auth.json',home/'auth.json');(home/'auth.json').chmod(0o600);(home/'config.toml').write_text('')
extra=['-c','model_provider="acceptance"','-c','model_providers.acceptance.name="OpenAI"','-c','model_providers.acceptance.base_url="https://chatgpt.com/backend-api/codex"','-c','model_providers.acceptance.wire_api="responses"','-c','model_providers.acceptance.requires_openai_auth=true','-c','model_providers.acceptance.supports_websockets=false','-c','model_reasoning_effort="low"']
if transport=='mcp':extra+=['-c','mcp_servers.usage_acceptance.command='+json.dumps(sys.executable),'-c','mcp_servers.usage_acceptance.args='+json.dumps([str(scripts/'media_mcp.py'),str(out/'config.json')]),'-c','mcp_servers.usage_acceptance.tool_timeout_sec=1200','-c','mcp_servers.usage_acceptance.tools.generate_once.approval_mode="approve"']
client=None
try:
 client=Client(Path(a.binary),home,out/'live',extra,proxy=a.proxy,ca=a.ca)
 params={'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'read-only','experimentalRawEvents':True,'model':a.harness_model}
 if transport=='dynamic':params['dynamicTools']=[{'type':'function','name':'live_external_media','description':'Execute the authorized real OpenRouter generation exactly once. Never retry.','inputSchema':{'type':'object','properties':{},'additionalProperties':False}}]
 thread=client.rpc('thread/start',params)['thread']['id']
 prompt=('Call MCP server usage_acceptance tool generate_once exactly once with empty arguments.' if transport=='mcp' else 'Call dynamic tool live_external_media exactly once with empty arguments.')+' This is a user-authorized real media usage acceptance. Do not use shell, native imagegen, other models, or retries. Reply Done after completion.'
 client.rpc('turn/start',{'threadId':thread,'input':[{'type':'text','text':prompt,'text_elements':[]}]})
 called=False;deadline=time.monotonic()+1300
 while True:
  event=client.wait(lambda v:v.get('method') in ['item/tool/call','turn/completed'],timeout=max(.1,deadline-time.monotonic()))
  if event['method']=='turn/completed':assert event['params']['turn']['status']=='completed';break
  if transport!='dynamic' or called:raise RuntimeError('Repeated or unexpected dynamic request; no resubmission')
  called=True
  with (out/'dynamic-stderr.log').open('wb') as err:child=subprocess.run([sys.executable,'-B',str(scripts/'provider_once.py'),'--config',str(out/'config.json')],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=err,timeout=1100)
  (out/'dynamic-stdout.txt').write_bytes(child.stdout)
  reports=[v for v in child.stdout.decode().splitlines() if v.startswith('CODEX_EXTERNAL_MODEL_USAGE_V1=')]
  result={'contentItems':[{'type':'inputText','text':v} for v in reports] or [{'type':'inputText','text':'Original request failed; do not retry'}],'success':child.returncode==0}
  (out/'dynamic-result.json').write_text(json.dumps(result,indent=2));client.send({'id':event['id'],'result':result})
 producer=json.loads((out/'provider/producer.json').read_text());expected=producer['reports'];assert producer['generation_posts']==1 and len(expected)==1 and 'completed_at' in producer
 def items():
  rows=[];cursor=None
  while True:
   page=client.rpc('thread/items/list',{'threadId':thread,'limit':2,**({'cursor':cursor} if cursor else {})});rows.extend(v['item'] for v in page['data']);cursor=page.get('nextCursor')
   if not cursor:return rows
 def check():
  calls=[v for v in items() if v['type']==('mcpToolCall' if transport=='mcp' else 'dynamicToolCall')];assert len(calls)==1 and calls[0].get('usage')==expected;return calls[0]
 item=check();events=[v['params']['item'] for v in client.pending if v.get('method')=='item/completed' and v.get('params',{}).get('item',{}).get('id')==item['id']];assert len(events)==1 and events[0]['usage']==expected
 (out/'completed-item.json').write_text(json.dumps(events[0],indent=2));client.close();client=None
 client=Client(Path(a.binary),home,out/'resumed',extra,proxy=a.proxy,ca=a.ca);client.rpc('thread/resume',{'threadId':thread,'excludeTurns':True});restored=check();assert restored['id']==item['id'];(out/'restored-item.json').write_text(json.dumps(restored,indent=2))
 (out/'result.json').write_text(json.dumps({'passed':True,'case':a.case,'generation_posts':1,'thread':thread,'item_id':item['id'],'exact_usage_v1':True,'quantities_remain_strings':True,'reloaded_history_matches':True},indent=2))
finally:
 if client:client.close()
 if (home/'sessions').exists():shutil.copytree(home/'sessions',out/'saved-sessions')
 shutil.rmtree(home)
