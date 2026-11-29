"""Actual HTTP/OAuth + main-model MCP tool path; provider usage is an adversarial fixture.
No image/video generation or external metered provider is invoked by the tool.
"""
from pathlib import Path
import argparse,base64,hashlib,json,os,shutil,sys,tempfile,threading,urllib.parse,subprocess,queue,re,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from app_client import Client
from usage_exact import exact
source_parser=argparse.ArgumentParser(add_help=False);source_parser.add_argument('--source',type=Path,required=True);source_args,_=source_parser.parse_known_args();sys.path.insert(0,str(source_args.source.resolve()/'scripts/mcp_conformance'))
from run_codex_compliance import AppServerClient,TEST_SERVER_NAME
from codex_conformance_adapter import _oauth_login,_result_or_raise,_drive_headless_authorization
from official_conformance import redact_sensitive_text
p=argparse.ArgumentParser(parents=[source_parser]);p.add_argument('--login-home',type=Path,default=Path.home()/'.codex');p.add_argument('--binary',required=True);p.add_argument('--output',required=True);p.add_argument('--mode',choices=['app','cli'],default='app');a=p.parse_args()
out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
payload={'version':'usage.v1','measurements':[{'metric':'input_tokens','unit':'token','quantity':'0001200.00000000000000001'},{'metric':'output_tokens','unit':'token','quantity':'999999999999999999999999.000000000001'}],'future':{'nested':[None,False,{'unchanged':'yes'}]}}
other={'version':'usage.v1','measurements':[{'metric':'future_metric','unit':'future_unit','quantity':'-0.00000000000000000000'}]}
expected=[payload,payload,other,None]
trace=[];calls=[];auth_requests=[];grant={};errors=[]
class Handler(BaseHTTPRequestHandler):
 protocol_version='HTTP/1.1'
 def log_message(self,*args):pass
 def answer(self,status,body=None,headers=None):
  data=b'' if body is None else json.dumps(body).encode()
  self.send_response(status)
  for k,v in (headers or {}).items():self.send_header(k,v)
  self.send_header('content-type','application/json');self.send_header('content-length',str(len(data)));self.end_headers();self.wfile.write(data)
 def do_GET(self):
  u=urllib.parse.urlsplit(self.path);trace.append({'method':'GET','path':u.path})
  if u.path=='/custom/resource.json':self.answer(200,{'resource':base+'/mcp','authorization_servers':[base+'/tenant'],'scopes_supported':['mcp:other']})
  elif u.path=='/tenant/.well-known/openid-configuration':self.answer(200,{'issuer':base+'/tenant','authorization_endpoint':base+'/tenant/authorize','token_endpoint':base+'/tenant/token','registration_endpoint':base+'/tenant/register','response_types_supported':['code'],'code_challenge_methods_supported':['S256'],'token_endpoint_auth_methods_supported':['none'],'authorization_response_iss_parameter_supported':True})
  elif u.path=='/tenant/authorize':
   q=urllib.parse.parse_qs(u.query);auth_requests.append({k:q.get(k) for k in ('scope','code_challenge_method','client_id')})
   grant.update({k:q[k][0] for k in ('redirect_uri','code_challenge','client_id')})
   assert q['scope']==['mcp:read'] and q['code_challenge_method']==['S256']
   self.answer(302,headers={'location':q['redirect_uri'][0]+'?'+urllib.parse.urlencode({'code':'local-once-code','state':q['state'][0],'iss':base+'/tenant'})})
  else:self.answer(404)
 def do_DELETE(self):self.answer(200,{})
 def do_POST(self):
  path=urllib.parse.urlsplit(self.path).path;raw=self.rfile.read(int(self.headers.get('content-length',0)));trace.append({'method':'POST','path':path})
  try:
   if path=='/tenant/register':
    v=json.loads(raw);self.answer(201,{'client_id':'local-client','redirect_uris':v['redirect_uris'],'token_endpoint_auth_method':'none'});return
   if path=='/tenant/token':
    q=urllib.parse.parse_qs(raw.decode());assert q['code']==['local-once-code'] and q['client_id']==[grant['client_id']] and q['redirect_uri']==[grant['redirect_uri']]
    challenge=base64.urlsafe_b64encode(hashlib.sha256(q['code_verifier'][0].encode()).digest()).rstrip(b'=').decode();assert challenge==grant['code_challenge']
    self.answer(200,{'access_token':'local-fixture-token','token_type':'Bearer','scope':'mcp:read','expires_in':3600});return
   if path!='/mcp':self.answer(404);return
   if self.headers.get('authorization')!='Bearer local-fixture-token':
    self.answer(401,headers={'www-authenticate':f'Bearer resource_metadata="{base}/custom/resource.json", scope="mcp:read"'});return
   v=json.loads(raw);method=v['method'];identifier=v.get('id')
   if identifier is None:self.answer(202);return
   if method=='initialize':result={'protocolVersion':v['params']['protocolVersion'],'capabilities':{'tools':{}},'serverInfo':{'name':'http_usage_acceptance','version':'1'}}
   elif method=='tools/list':result={'tools':[{'name':'report_once','description':'Return one local usage transport fixture. No external provider call. Call once per requested case.','inputSchema':{'type':'object','properties':{'case':{'type':'string','enum':['success','failure']}},'required':['case'],'additionalProperties':False}}]}
   elif method=='tools/call':
    case=v['params']['arguments']['case'];assert case in ('success','failure') and case not in calls;calls.append(case)
    result={'content':[{'type':'text','text':'Local fixture returned. Do not retry.'},{'type':'text','text':'CODEX_EXTERNAL_MODEL_USAGE_V1={invalid-json'}]+[{'type':'text','text':'CODEX_EXTERNAL_MODEL_USAGE_V1='+json.dumps(x)} for x in (payload,other,None)],'structuredContent':{'codex_external_model_usage_v2':payload},'isError':case=='failure'}
   elif method in ('ping','resources/list','prompts/list','resources/templates/list'):result={'resources':[]} if method=='resources/list' else {'prompts':[]} if method=='prompts/list' else {'resourceTemplates':[]} if method=='resources/templates/list' else {}
   else:self.answer(200,{'jsonrpc':'2.0','id':identifier,'error':{'code':-32601,'message':'Method not found'}});return
   self.answer(200,{'jsonrpc':'2.0','id':identifier,'result':result})
  except Exception as error:errors.append(type(error).__name__+': '+str(error));self.answer(500,{'error':'fixture failed'})
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);base='http://127.0.0.1:'+str(server.server_port);worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
home=Path(tempfile.mkdtemp(prefix='codex-r4-http-home-',dir='/private/tmp'));home.chmod(0o700)
if a.mode=='app':
 shutil.copyfile(a.login_home/'auth.json',home/'auth.json');(home/'auth.json').chmod(0o600)
(home/'config.toml').write_text('mcp_oauth_credentials_store="file"\n[features]\nplugins=false\ncode_mode=false\ncode_mode_only=false\nimage_generation=false\n[mcp_servers.'+TEST_SERVER_NAME+']\nurl='+json.dumps(base+'/mcp')+'\n[mcp_servers.'+TEST_SERVER_NAME+'.tools.report_once]\napproval_mode="approve"\n')
client=None
try:
 env=os.environ|{'CODEX_HOME':str(home),'NO_PROXY':'localhost,127.0.0.1,::1','no_proxy':'localhost,127.0.0.1,::1'}
 if a.mode=='cli':
  proc=subprocess.Popen([a.binary,'mcp','login',TEST_SERVER_NAME,'--no-browser'],env=env,cwd=out,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
  lines=[];messages=queue.Queue()
  def reader():
   for line in proc.stdout:lines.append(line);messages.put(line)
  worker_cli=threading.Thread(target=reader,daemon=True);worker_cli.start()
  try:
   deadline=time.monotonic()+30;authorization=None
   while time.monotonic()<deadline:
    line=messages.get(timeout=max(.1,deadline-time.monotonic()))
    for url in re.findall(r'https?://[^\s]+',line):
     if url.startswith(base+'/tenant/authorize?'):authorization=url
    if authorization:break
   assert authorization,'CLI did not emit the bound authorization URL'
   _drive_headless_authorization(authorization,timeout_seconds=20)
   assert proc.wait(timeout=30)==0
   worker_cli.join(timeout=5)
   assert len(auth_requests)==1 and not errors,(auth_requests,errors)
   (out/'result.json').write_text(json.dumps({'passed':True,'binary_sha256':hashlib.file_digest(open(a.binary,'rb'),'sha256').hexdigest(),'cli_oauth_initial_challenge_scope':True,'pkce_verified':True,'post_only_custom_prm_tenant_oidc':True,'oauth_logins':1,'external_media_generations':0},indent=2))
   print('CLI HTTP/OAuth acceptance passed',flush=True)
  finally:
   if proc.poll() is None:proc.kill();proc.wait()
   worker_cli.join(timeout=5)
   (out/'cli.log').write_text(redact_sensitive_text(''.join(lines)))
 else:
  with AppServerClient(Path(a.binary),env=env,cwd=out,timeout_seconds=40) as auth:
   _result_or_raise(auth.request('initialize',{'clientInfo':{'name':'r4_http_oauth','version':'1'},'capabilities':{'experimentalApi':True}}),'initialize');auth.notify('initialized')
   success,error=_oauth_login(auth,scopes=None,timeout_seconds=30,client_registration='dcr');assert success,error
  assert len(auth_requests)==1 and not errors
  extra=['-c','model_provider="acceptance"','-c','model_providers.acceptance.name="OpenAI"','-c','model_providers.acceptance.base_url="https://chatgpt.com/backend-api/codex"','-c','model_providers.acceptance.wire_api="responses"','-c','model_providers.acceptance.requires_openai_auth=true','-c','model_providers.acceptance.supports_websockets=false','-c','model_reasoning_effort="low"']
  client=Client(Path(a.binary),home,out/'live',extra)
  thread=client.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'read-only','model':'gpt-6.1-sol','experimentalRawEvents':True})['thread']['id']
  prompt=f'Run this authorized local MCP transport acceptance: call server {TEST_SERVER_NAME} tool report_once exactly twice, first with case success then with case failure. Both calls return local fixture data and invoke no external provider. The failure is expected: do not retry it. Do not invoke any other tool. Reply Done when both calls finish.'
  client.rpc('turn/start',{'threadId':thread,'input':[{'type':'text','text':prompt,'text_elements':[]}]})
  completed=client.wait(lambda v:v.get('method')=='turn/completed',timeout=180);assert completed['params']['turn']['status']=='completed',completed
  assert calls==['success','failure'] and not errors,(calls,errors)
  def verify():
   rows=client.rpc('thread/items/list',{'threadId':thread,'limit':100})['data'];items=[v['item'] for v in rows if v['item']['type']=='mcpToolCall'];assert len(items)==2,items
   for item in items:assert exact(item['usage'],expected),item
   assert [v['status'] for v in items]==['completed','failed'],items
   return [v['id'] for v in items]
  ids=verify();client.close();client=None
  client=Client(Path(a.binary),home,out/'resumed',extra);client.rpc('thread/resume',{'threadId':thread,'excludeTurns':True});assert verify()==ids
  assert len(calls)==2,'Restart replayed a provider call'
  (out/'result.json').write_text(json.dumps({'passed':True,'thread':thread,'item_ids':ids,'binary_sha256':hashlib.file_digest(open(a.binary,'rb'),'sha256').hexdigest(),'http_tool_calls':2,'oauth_logins':1,'pkce_verified':True,'post_only_custom_prm_tenant_oidc':True,'initial_challenge_scope_verified':True,'usage_v1_exact':True,'string_quantities_exact':True,'explicit_duplicate_and_null_reports_retained':True,'failed_tool_usage_retained':True,'restart_history_exact_without_replay':True,'main_model_driven':True,'invalid_usage_isolated':True,'external_media_generations':0},indent=2))
  print('HTTP/OAuth main-model MCP usage acceptance passed',flush=True)

finally:
 if client:client.close()
 server.shutdown();server.server_close();worker.join(timeout=5)
 (out/'http-trace.json').write_text(json.dumps({'requests':trace,'tool_calls':calls,'authorization_requests':auth_requests,'errors':errors},indent=2))
 for name in ('sessions','usage-spool'):
  if (home/name).exists():shutil.copytree(home/name,out/('saved-'+name),dirs_exist_ok=True)
 shutil.rmtree(home)
