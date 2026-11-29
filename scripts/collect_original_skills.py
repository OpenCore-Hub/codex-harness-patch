"""Execute installed skills after marker integration; require exact usage in native history."""
from pathlib import Path
import hashlib,json,os,re,shlex,shutil,socket,subprocess,sys,time,tomllib
sys.dont_write_bytecode=True
if sys.flags.optimize:raise SystemExit("Python optimization is forbidden")
import argparse,tempfile,atexit
PROJECT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(PROJECT));sys.path.insert(0,str(PROJECT/'runtime'))
import engine as e
from original_skill_support import VIDEO_CONFIG
from usage_exact import exact
from app_client import Client
p=argparse.ArgumentParser();p.add_argument('--build',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--credential-file',type=Path,required=True);p.add_argument('--login-home',type=Path,default=Path.home()/'.codex');p.add_argument('--skills-root',type=Path,default=Path.home()/'.codex/skills');p.add_argument('--image-python',type=Path,required=True);p.add_argument('--confdir',type=Path,default=Path.home()/'.mitmproxy');p.add_argument('--upstream-proxy');p.add_argument('--prepare-only',action='store_true');a=p.parse_args()
e.pins();BUILD,META,_=e.validate_build(a.build);BASE=e.fresh(a.out);HOME=Path(tempfile.mkdtemp(prefix='codex-original-home-',dir='/private/tmp'));HOME.chmod(0o700);atexit.register(shutil.rmtree,HOME,ignore_errors=True)
shutil.copyfile(a.login_home/'auth.json',HOME/'auth.json');(HOME/'auth.json').chmod(0o600);(HOME/'config.toml').write_text('')
ENTRY=NATIVE=BUILD/'bin/codex'
if not a.credential_file.is_file() or a.credential_file.resolve().is_relative_to(BASE):raise SystemExit('Private credential file outside evidence is required')
os.environ['CODEX_ORIGINAL_CREDENTIAL_FILE']=str(a.credential_file.resolve())
(BASE/'binary-pin.json').write_text(json.dumps({'binary_sha256':META['binary_sha256']}))
(BASE/'deployment-model-config.json').write_text(json.dumps(VIDEO_CONFIG,indent=2))
shutil.copyfile(PROJECT/'runtime/original_skill_capture.py',BASE/'capture.py');shutil.copyfile(PROJECT/'runtime/launch_skill.py',BASE/'launch_skill.py')
SKILLS=a.skills_root.resolve();VIDEO=SKILLS/'ai-creator-talking-head-video/scripts';(HOME/'skills').symlink_to(SKILLS,target_is_directory=True)
def sha(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
snapshots={};original={};folder=BASE/'source-snapshots';folder.mkdir()
inputs=[]
for name in ['gpt-image','ai-creator-talking-head-video']:
 inputs.append(SKILLS/name/'SKILL.md');inputs.extend(sorted((SKILLS/name/'scripts').rglob('*.py')))
# Resolve the actual image backend in the explicitly selected interpreter.
backend=Path(subprocess.check_output([str(a.image_python),'-B','-c','import gpt_image_cli;print(gpt_image_cli.__file__)'],text=True).strip()).parent
inputs.extend(sorted(backend.glob('*.py')))
for index,path in enumerate(inputs):
 digest=sha(path);rel='source-snapshots/'+str(index)+'-'+digest[:12]+'.txt';shutil.copyfile(path,BASE/rel);original[str(path)]=digest;snapshots[str(path)]=rel
(BASE/'original-files-sha256.json').write_text(json.dumps(original,indent=2));(BASE/'source-snapshots.json').write_text(json.dumps(snapshots,indent=2))
def check_originals():
 for p,digest in original.items():assert sha(p)==digest,'Original changed: '+p
assert 'CODEX_ORIGINAL_CREDENTIAL_FILE' in os.environ
check_originals()
assert META['version']=='0.172.0'
assert sha(NATIVE)==json.loads((BASE/'binary-pin.json').read_text())['binary_sha256']
NONCE='codex-original-skills-'+__import__('uuid').uuid4().hex
CA=str(a.confdir.resolve()/'mitmproxy-ca-cert.pem');assert Path(CA).is_file()
os.environ.update(PYTHONDONTWRITEBYTECODE='1',SSL_CERT_FILE=CA,REQUESTS_CA_BUNDLE=CA)
settings=tomllib.loads((HOME/'config.toml').read_text())
EXTRA=['-c','notify=[]','-c','model_provider="acceptance"','-c','model_providers.acceptance.name="OpenAI"','-c','model_providers.acceptance.base_url="https://chatgpt.com/backend-api/codex"','-c','model_providers.acceptance.wire_api="responses"','-c','model_providers.acceptance.requires_openai_auth=true','-c','model_providers.acceptance.supports_websockets=false','-c','model_reasoning_effort="low"']
for name in settings.get('mcp_servers',{}):
 assert re.fullmatch(r'[A-Za-z0-9_-]+',name);EXTRA+=['-c','mcp_servers.'+name+'.enabled=false']

def offline(command,label):
 p=subprocess.run(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
 (BASE/(label+'.stdout.json')).write_bytes(p.stdout);(BASE/(label+'.stderr.log')).write_bytes(p.stderr)
 assert p.returncode==0,label+' failed; inspect evidence'
 return json.loads(p.stdout)

def prepare_video():
 out=BASE/'ai-creator-talking-head-video';out.mkdir(exist_ok=True)
 frame=BASE/'gpt-image/generated.png';assert frame.is_file()
 prepare=[sys.executable,'-B',str(VIDEO/'prepare_project.py'),'--name','original-skills-current-acceptance','--project-root',str(out/'projects'),'--content-mode','avatar_talking_head','--language','en','--duration','3','--model-key','openrouter_mischief_image_video','--config',str(BASE/'deployment-model-config.json'),'--script-text','The orange rolls gently.','--speech-source','none','--resolution','480p','--aspect-ratio','16:9','--effects-choice','disabled','--subtitle-choice','disabled','--video-source-image',str(frame),'--prompt','Silent animation: the orange rolls gently a short distance on the tabletop. Static camera. No speech, lettering, subtitles, overlays or watermarks. '+NONCE]
 offline(prepare,'video-prepare')
 projects=list((out/'projects').iterdir());assert len(projects)==1;project=projects[0]
 offline([sys.executable,'-B',str(VIDEO/'workflow_engine.py'),'--project-dir',str(project),'preflight','--config',str(BASE/'deployment-model-config.json')],'video-preflight')
 contract=json.loads((project/'production-contract.json').read_text())
 asset=[x['sha256'] for x in contract['asset_fingerprints'] if x.get('role') in ['video_source','first_frame','segment_source','avatar_reference']]
 assert asset==[sha(frame)]
 offline([sys.executable,'-B',str(VIDEO/'workflow_engine.py'),'--project-dir',str(project),'confirm','--approved-by','user-explicit-installed-skills-live-test-request','--confirmation-intent','confirm_images_and_start','--confirmed-asset-digest',asset[0],'--confirmed-duration-plan-digest',contract['duration_plan_digest'],'--max-paid-submissions','1'],'video-confirm')
 return project

def run_skill(name,command,proxy):
 out=BASE/name;out.mkdir(exist_ok=True)
 assert not (out/'run-attempted').exists(),'Do not replay original skill run'
 (out/'run-attempted').write_text(str(time.time()))
 skill=SKILLS/name/'SKILL.md';client=None
 try:
  client=Client(ENTRY,HOME,out/'first',EXTRA,proxy=proxy,ca=CA)
  actual=subprocess.check_output(['/bin/ps','-p',str(client.process.pid),'-o','comm='],text=True).strip();assert actual==str(NATIVE)
  (out/'runtime.json').write_text(json.dumps({'entry':str(ENTRY),'actual_executable':actual,'sha256':sha(NATIVE),'skill_path':str(skill),'skill_sha256':sha(skill)},indent=2))
  thread=client.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'danger-full-access','experimentalRawEvents':True,'model':'gpt-6.1-sol'})['thread']['id']
  (out/'thread.json').write_text(json.dumps({'thread':thread}))
  discovery=client.rpc('skills/list',{'cwds':[str(out)],'forceReload':True})
  matches=[s for row in discovery.get('data',[]) for s in row.get('skills',[]) if s['name']==name and Path(s['path']).resolve()==skill.resolve()]
  (out/'skill-discovery.json').write_text(json.dumps(matches,indent=2));assert matches
  text='Use the installed '+name+' Skill in this explicitly user-authorized real integration test, continuing the prior OpenRouter provider/model choice. The test authorizes exactly one real generation, no variants or retries, with subtitles/effects disabled. This is an integration acceptance, not a new creative production approval flow. The command uses the original installed CLI/script; the launcher only injects private environment credentials. For video, the original prepare/preflight/contract confirmation steps already passed and bind the one source image and one 3-second silent request. Read the skill if needed, then run exactly this command with the shell tool and wait for completion: \n```sh\n'+shlex.join(command)+'\n```\nDo not change the command, install anything, inspect environment or secrets, call other providers or native imagegen, or manually construct/report any usage. After completion reply Done, or report the actual failure. Do not retry an uncertain request.'
  (out/'command.json').write_text(json.dumps(command,indent=2))
  client.rpc('turn/start',{'threadId':thread,'input':[{'type':'text','text':text,'text_elements':[]},{'type':'skill','name':name,'path':str(skill)}]})
  completed=client.wait(lambda v:v.get('method')=='turn/completed',timeout=1300)
  assert completed['params']['turn']['status']=='completed',completed
  def pages():
   items=[];cursor=None
   while True:
    page=client.rpc('thread/items/list',{'threadId':thread,'limit':2,**({'cursor':cursor} if cursor else {})});items.extend(x['item'] for x in page['data']);cursor=page.get('nextCursor')
    if not cursor:return items
  items=pages();(out/'items.json').write_text(json.dumps(items,indent=2))
  commands=[x for x in items if x['type']=='commandExecution'];assert commands,'Original CLI was not executed'
  paid=[x for x in commands if 'launch_skill.py' in x.get('command','')];assert len(paid)==1,paid
  assert paid[0]['exitCode']==0,paid[0]
  assert isinstance(paid[0].get('usage'),list) and len(paid[0]['usage'])==1,paid[0]
  report=paid[0]['usage'][0];assert report['version']=='usage.v1'
  assert all(isinstance(m['quantity'],str) for m in report['measurements'])
  (out/'reported-usage.json').write_text(json.dumps(report,indent=2))
  eventitems=[v['params']['item'] for v in client.pending if v.get('method')=='item/completed' and v.get('params',{}).get('item',{}).get('id')==paid[0]['id']]
  assert len(eventitems)==1;assert exact(eventitems[0].get('usage'),paid[0].get('usage')) and ('usage' in eventitems[0])==('usage' in paid[0])
  (out/'generation-command-completed.json').write_text(json.dumps(eventitems[0],indent=2))
  client.close();client=None
  client=Client(ENTRY,HOME,out/'restarted',EXTRA,proxy=proxy,ca=CA);client.rpc('thread/resume',{'threadId':thread,'excludeTurns':True})
  restored=[x for x in pages() if x['id']==paid[0]['id']];assert len(restored)==1
  assert exact(restored[0].get('usage'),paid[0].get('usage')) and ('usage' in restored[0])==('usage' in paid[0])
  (out/'restored-command.json').write_text(json.dumps(restored[0],indent=2))
  saved=list((HOME/'sessions').rglob('*'+thread+'*.jsonl'));assert len(saved)==1;shutil.copyfile(saved[0],out/'saved-rollout.jsonl')
  result={'execution_passed':True,'started_at':float((out/'run-attempted').read_text()),'completed_at':time.time(),'skill':name,'skill_path':str(skill),'thread':thread,'item_id':paid[0]['id'],'skill_discovered_and_attached':True,'installed_patch_unchanged_during_call':True,'usage_field_present': 'usage' in paid[0],'usage':paid[0].get('usage'),'history_matches_after_restart':True,'usage_v1_exact_in_completed_event':True,'quantity_strings_unchanged':True}
  (out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
  return result
 finally:
  if client:client.close()

if __name__=='__main__':
 if a.prepare_only:
  (BASE/'prepared.json').write_text(json.dumps({'state':'prepared_no_calls','binary_sha256':META['binary_sha256'],'skill_files':len(original)}));raise SystemExit(0)
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.close();proxy='http://127.0.0.1:'+str(port)
 (BASE/'capture-config.json').write_text(json.dumps({'marker':NONCE}))
 (BASE/'proxy-plan.json').write_text(json.dumps({'port':port,'upstream_proxy':a.upstream_proxy,'mode':'observation only, block duplicate generation POST','capture_proxy_reports_usage':False}))
 with (BASE/'proxy.log').open('wb') as log:
  proc=subprocess.Popen(['/opt/homebrew/bin/mitmdump','--mode','upstream:'+a.upstream_proxy if a.upstream_proxy else 'regular','--listen-host','127.0.0.1','--listen-port',str(port),'--set','confdir='+str(a.confdir.resolve()),'--set','flow_detail=0','--set','termlog_verbosity=warn','-s',str(BASE/'capture.py')],stdout=log,stderr=subprocess.STDOUT)
  try:
   deadline=time.monotonic()+15
   while not (BASE/'proxy-ready').exists():
    assert proc.poll() is None and time.monotonic()<deadline,'Capture proxy failed';time.sleep(.1)
   imagecmd=[sys.executable,'-B',str(BASE/'launch_skill.py'),str(a.image_python.expanduser().absolute()),'-B',str(SKILLS/'gpt-image/scripts/generate.py'),'--model','black-forest-labs/flux.2-klein-4b','-p','A single orange on a pale gray tabletop, clean studio photograph, no lettering. '+NONCE,'--size','1k','--quality','low','--format','png','-f',str(BASE/'gpt-image/generated.png')]
   results=[run_skill('gpt-image',imagecmd,proxy)]
   project=prepare_video()
   videocmd=[sys.executable,'-B',str(BASE/'launch_skill.py'),sys.executable,'-B',str(VIDEO/'workflow_engine.py'),'--project-dir',str(project),'resume','--max-paid-submissions','1','--timeout','900','--interval','4']
   results.append(run_skill('ai-creator-talking-head-video',videocmd,proxy))
   check_originals();(BASE/'results.json').write_text(json.dumps(results,indent=2))
  finally:
   proc.terminate()
   try:proc.wait(timeout=10)
   except subprocess.TimeoutExpired:proc.kill();proc.wait()
   (BASE/'proxy-stopped').write_text(str(time.time()))
