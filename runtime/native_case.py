"""One genuine native imagegen call via code mode, with independent HTTP capture."""
from pathlib import Path
import argparse,base64,hashlib,json,os,shutil,socket,subprocess,sys,tempfile,time,uuid
sys.dont_write_bytecode=True
if sys.flags.optimize:raise SystemExit('Python optimization is forbidden')
from app_client import Client
p=argparse.ArgumentParser();p.add_argument('--binary',required=True);p.add_argument('--output',required=True);p.add_argument('--proxy-port',type=int,required=True);p.add_argument('--upstream-proxy');p.add_argument('--confdir',required=True);p.add_argument('--codex-home',required=True);p.add_argument('--harness-model',required=True);a=p.parse_args()
out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
marker=os.environ['CODEX_MAINT_MARKER'];port=a.proxy_port;ca=str(Path(a.confdir)/'mitmproxy-ca-cert.pem')
with socket.socket() as probe:
 if probe.connect_ex(('127.0.0.1',port))==0:raise RuntimeError('Capture port occupied; no call made')
template=Path(__file__).with_name('native_capture.py')
addon=template.read_text().replace('CURRENT_NATIVE_MARKER',marker)
addon=addon.replace('def request(flow):', """native_posts = 0
def request(flow):
    global native_posts
    path = flow.request.path.split('?',1)[0]
    if path.endswith(('/images/generations','/images/edits')):
        native_posts += 1
        try: candidate = json.loads(flow.request.content)
        except Exception: candidate = {}
        if native_posts > 1 or MARK not in candidate.get('prompt',''):
            flow.response = http.Response.make(409, b'{"error":"additional or unbound native generation blocked by acceptance"}', {'Content-Type':'application/json'})
            append('blocked-generations.jsonl', {'attempt':native_posts,'time':time.time()})
            return
""")
(out/'capture.py').write_text(addon)
home=Path(tempfile.mkdtemp(prefix='codex-native-home-'));home.chmod(0o700)
shutil.copyfile(str(Path(a.codex_home)/'auth.json'),home/'auth.json');(home/'auth.json').chmod(0o600);(home/'config.toml').write_text('')
proxy=None;client=None;proxy_log=(out/'proxy.log').open('wb')
extra=['-c','features.image_generation=true','-c','features.code_mode_only=true','-c','features.code_mode=true','-c','model_provider="acceptance"','-c','model_providers.acceptance.name="OpenAI"','-c','model_providers.acceptance.base_url="https://chatgpt.com/backend-api/codex"','-c','model_providers.acceptance.wire_api="responses"','-c','model_providers.acceptance.requires_openai_auth=true','-c','model_providers.acceptance.supports_websockets=false','-c','model_reasoning_effort="low"']
try:
 proxy=subprocess.Popen([shutil.which('mitmdump'),'--mode','upstream:'+a.upstream_proxy if a.upstream_proxy else 'regular','--listen-host','127.0.0.1','--listen-port',str(port),'--set','confdir='+a.confdir,'--set','flow_detail=0','--set','termlog_verbosity=warn','-s',str(out/'capture.py')],stdout=proxy_log,stderr=subprocess.STDOUT)
 deadline=time.monotonic()+20
 while not (out/'proxy-ready').exists():
  if proxy.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Capture proxy failed; no generation requested')
  time.sleep(.1)
 client=Client(Path(a.binary),home,out/'live',extra,proxy='http://127.0.0.1:'+str(port),ca=ca)
 thread=client.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'experimentalRawEvents':True,'approvalPolicy':'never','sandbox':'read-only','model':a.harness_model})['thread']['id']
 prompt='Use the built-in imagegen exactly once through code mode for this user authorized acceptance. Execute: const result = await tools.image_gen__imagegen({prompt:"Studio photograph of a single plain teal ceramic cup on a pale gray tabletop, no lettering. '+marker+'",transparent_background:false}); text("LIVE_RESULT_'+marker+'="+JSON.stringify({usage:result.usage})); generatedImage(result); Do not retry, use shell, or call external image APIs. After completion reply Done.'
 client.rpc('turn/start',{'threadId':thread,'input':[{'type':'text','text':prompt,'text_elements':[]}]})
 completion=client.wait(lambda v:v.get('method')=='turn/completed',timeout=600)
 assert completion['params']['turn']['status']=='completed',completion
 captures=list(out.glob('image-response-*.body.json'));assert len(captures)==1,len(captures)
 raw=json.loads(captures[0].read_text());assert 'usage' in raw
 items=client.rpc('thread/items/list',{'threadId':thread,'limit':100})['data']
 image=[v['item'] for v in items if v['item']['type']=='imageGeneration'];assert len(image)==1,image
 assert 'usage' in image[0]
 assert image[0].get('usage')==raw['usage'],(image[0].get('usage'),raw['usage'])
 outputs=[json.loads(v) for v in (out/'actual-tool-outputs.jsonl').read_text().splitlines()]
 texts=[entry['text'] for output in outputs for entry in output['item']['output'] if entry.get('type')=='input_text']
 prefix='LIVE_RESULT_'+marker+'='
 line=next(text for text in texts if text.startswith(prefix))
 actual=json.loads(line[len(prefix):]);assert 'usage' in actual and actual['usage']==raw['usage']
 (out/'actual-code-mode-result.json').write_text(json.dumps(actual,indent=2))
 frames=[json.loads(v) for v in (out/'live/events.jsonl').read_text().splitlines()]
 calls=[v['params']['item'] for v in frames if v.get('method')=='rawResponseItem/completed' and v['params']['item'].get('type')=='custom_tool_call' and 'tools.image_gen__imagegen(' in v['params']['item'].get('input','')]
 assert len(calls)==1 and calls[0]['input'].count('tools.image_gen__imagegen(')==1
 assert any(output['item']['call_id']==calls[0]['call_id'] for output in outputs)
 assert raw['data'][0]['generation_id']==image[0]['generationId']

 for row in raw.get('data',[]):
  if row.get('b64_json'):(out/'generated.png').write_bytes(base64.b64decode(row['b64_json']))
 client.close();client=None
 client=Client(Path(a.binary),home,out/'resumed',extra,proxy='http://127.0.0.1:'+str(port),ca=ca);client.rpc('thread/resume',{'threadId':thread,'excludeTurns':True})
 reloaded=client.rpc('thread/items/list',{'threadId':thread,'limit':100})['data']
 restored=[v['item'] for v in reloaded if v['item']['type']=='imageGeneration'];assert len(restored)==1 and 'usage' in restored[0] and restored[0]['usage']==raw['usage']
 helper=Path(a.binary).with_name('codex-code-mode-host')
 (out/'result.json').write_text(json.dumps({'passed':True,'native_generations':1,'native_usage_exact_upstream':True,'code_mode_result_observed':True,'reloaded_history_matches':True,'thread':thread,'item_id':image[0]['id'],'helper_sha256':hashlib.file_digest(helper.open('rb'),'sha256').hexdigest()},indent=2));print('Native imagegen passed',flush=True)
finally:
 if client:client.close()
 if proxy:
  proxy.terminate()
  try:proxy.wait(timeout=10)
  except subprocess.TimeoutExpired:proxy.kill();proxy.wait()
 proxy_log.close()
 if (home/'sessions').exists():shutil.copytree(home/'sessions',out/'saved-sessions')
 shutil.rmtree(home)
