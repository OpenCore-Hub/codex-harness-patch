"""Current-only per-case entry: one fresh generation, independent capture, no replay."""
from pathlib import Path
import argparse,hashlib,json,os,shutil,socket,subprocess,sys,time,uuid
sys.dont_write_bytecode=True
if sys.flags.optimize:raise SystemExit('Python optimization is forbidden')
CASES=['native-imagegen','image-mcp','image-dynamic','video-mcp','video-dynamic']
p=argparse.ArgumentParser();p.add_argument('--case',choices=CASES,required=True);p.add_argument('--output',required=True);p.add_argument('--codex-bin',required=True);p.add_argument('--credential-file');p.add_argument('--first-frame');p.add_argument('--codex-home',required=True);p.add_argument('--mitmproxy-confdir',default=str(Path.home()/'.mitmproxy'));p.add_argument('--harness-model',default='gpt-6.1-sol');p.add_argument('--upstream-proxy');p.add_argument('--proxy-port',type=int,default=18891);p.add_argument('--prepare-only',action='store_true');a=p.parse_args()
root=Path(__file__).parent;out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
marker='codex-live-'+os.environ['CODEX_USAGE_MAINT_SESSION']+'-'+a.case+'-'+uuid.uuid4().hex
binary=Path(a.codex_bin).resolve();ca=Path(a.mitmproxy_confdir).resolve()/'mitmproxy-ca-cert.pem'
plan={'case':a.case,'session':os.environ['CODEX_USAGE_MAINT_SESSION'],'marker':marker,'binary_sha256':hashlib.sha256(binary.read_bytes()).hexdigest(),'prepared_only':a.prepare_only,'generation_post_cap':1}
(out/'plan.json').write_text(json.dumps(plan,indent=2))
if a.first_frame:
 frame=Path(a.first_frame).resolve()
 if not frame.is_file():raise SystemExit('First frame missing; no generation requested')
 shutil.copyfile(frame,out/'first-frame.png');a.first_frame=str(out/'first-frame.png')
if a.prepare_only:print(json.dumps(plan));raise SystemExit(0)
if not shutil.which('mitmdump') or not ca.is_file():raise SystemExit('Existing mitmdump and CA are required; no generation requested')
if not (Path(a.codex_home)/'auth.json').is_file():raise SystemExit('Existing Codex login is required; no generation requested')
if a.case!='native-imagegen':
 if not a.credential_file or not Path(a.credential_file).is_file() or Path(a.credential_file).resolve().is_relative_to(out):raise SystemExit('Private credential file outside evidence is required')
 if a.case.startswith('video') and (not a.first_frame or not Path(a.first_frame).is_file()):raise SystemExit('Fresh first frame is required; no generation requested')
with socket.socket() as probe:
 if probe.connect_ex(('127.0.0.1',a.proxy_port))==0:raise SystemExit('Capture port occupied; no process stopped or generation requested')
env=os.environ.copy();env.update(CODEX_MAINT_MARKER=marker,PYTHONDONTWRITEBYTECODE='1',SSL_CERT_FILE=str(ca))
proxy=None;started=time.time()
try:
 if a.case=='native-imagegen':
  command=[sys.executable,'-B',str(root/'native_case.py'),'--binary',str(binary),'--output',str(out/'case'),'--proxy-port',str(a.proxy_port),'--confdir',a.mitmproxy_confdir,'--codex-home',a.codex_home,'--harness-model',a.harness_model]
  if a.upstream_proxy:command+=['--upstream-proxy',a.upstream_proxy]
 else:
  capture=out/'capture';capture.mkdir();shutil.copyfile(root/'capture.py',capture/'capture.py');(capture/'capture-config.json').write_text(json.dumps({'marker':marker}))
  with (out/'proxy.log').open('wb') as log:
   proxy=subprocess.Popen([shutil.which('mitmdump'),'--mode','upstream:'+a.upstream_proxy if a.upstream_proxy else 'regular','--listen-host','127.0.0.1','--listen-port',str(a.proxy_port),'--set','confdir='+a.mitmproxy_confdir,'--set','flow_detail=0','--set','termlog_verbosity=warn','-s',str(capture/'capture.py')],stdout=log,stderr=subprocess.STDOUT)
  deadline=time.monotonic()+20
  while not (capture/'proxy-ready').exists():
   if proxy.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Capture proxy failed before generation')
   time.sleep(.1)
  command=[sys.executable,'-B',str(root/'media_case.py'),'--binary',str(binary),'--output',str(out/'case'),'--case',a.case,'--credential-file',a.credential_file,'--codex-home',a.codex_home,'--harness-model',a.harness_model,'--proxy','http://127.0.0.1:'+str(a.proxy_port),'--ca',str(ca)]
  if a.first_frame:command+=['--first-frame',str(Path(a.first_frame).resolve())]
 with (out/'driver.log').open('wb') as log:r=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT)
 if r.returncode:raise RuntimeError('Real generation/verification failed; preserve original job, never resubmit')
 from evidence_lib import verify_native,verify_media
 result=verify_native(out,plan['binary_sha256']) if a.case=='native-imagegen' else verify_media(out,plan['binary_sha256'])
 (out/'verification.json').write_text(json.dumps(result,indent=2))
 (out/'run.json').write_text(json.dumps({'passed':True,'started_at':started,'ended_at':time.time(),'marker':marker,'binary_sha256':plan['binary_sha256']},indent=2))
 print(json.dumps(result))
finally:
 if proxy:
  proxy.terminate()
  try:proxy.wait(timeout=10)
  except subprocess.TimeoutExpired:proxy.kill();proxy.wait()
