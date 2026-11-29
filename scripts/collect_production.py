#!/usr/bin/env python3
"""Collect fresh local production proofs. Never generates images or videos.

Each invocation uses a new output directory. An interrupted invocation remains
unqualified; its evidence is retained for diagnosis, never silently replayed.
"""
from pathlib import Path
import argparse,concurrent.futures,json,os,shutil,subprocess,sys,time,threading
sys.dont_write_bytecode=True
if sys.flags.optimize:raise SystemExit('Normal Python is required')
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import engine as e
import production_gate as gate
from runtime.acceptance_process import run as run_process

def commands(build,out,target,sdk_source=None,include_model=False,login_home=None):
 py=[sys.executable,'-B'];binary=build/'bin/codex';sdk=build/'check/source/sdk/python/src/openai_codex/usage_reporter.py'
 script=lambda name:py+[str(ROOT/'scripts'/name)]
 cases={
  'capture-module':script('test_capture_module.py')+['--build',str(build),'--target-dir',str(target),'--out',str(out/'capture-module')],
  'stream-markers':script('accept_stream_markers.py')+['--binary',str(binary),'--sdk',str(sdk),'--out',str(out/'stream-markers')],
  'unified-markers':script('accept_unified_markers.py')+['--binary',str(binary),'--sdk',str(sdk),'--out',str(out/'unified-markers')],
  'crash':script('accept_crash.py')+['--binary',str(binary),'--sdk',str(sdk),'--output',str(out/'crash')],
  'quota-completion':script('accept_quota_completion.py')+['--binary',str(binary),'--sdk',str(sdk),'--output',str(out/'quota-completion')],
  'native-release':script('check_native_release.py')+['--build',str(build),'--out',str(out/'native-release')],
  'http-oauth-cli':script('check_http_oauth_usage.py')+['--binary',str(binary),'--source',str(build/'check/source'),'--output',str(out/'http-oauth-cli'),'--mode','cli'],
 }
 for name,interval in [('full-process-soak',900),('continuous-process-hour',3600)]:
  cases[name]=script('full_process_soak.py')+['--build',str(build),'--out',str(out/name),'--seconds','3600','--restart-seconds',str(interval)]
 cases['soak']=script('run_capture_soak.py')+['--build',str(build),'--capture-module',str(out/'capture-module'),'--out',str(out/'soak')]
 if sdk_source:cases['sdk']=script('run_sdk_tests.py')+['--binary',str(binary),'--build',str(build),'--source',str(sdk_source),'--output',str(out/'sdk')]
 if include_model:cases['http-oauth-app']=script('check_http_oauth_usage.py')+['--binary',str(binary),'--source',str(build/'check/source'),'--output',str(out/'http-oauth-app'),'--mode','app','--login-home',str(login_home)]
 suite={'transaction-tests.log':'test_transaction','activation-tests.log':'test_activation_transaction','bundled-sdk-fault-tests.log':'test_sdk_receipts','receipt-tests.log':'test_sdk_receipts','capacity-retirement-tests.log':'test_confirmed_ticket_capacity'}
 for name,module in suite.items():cases[name]=py+['-m','unittest',module,'-v']
 return cases

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--build',type=Path,required=True);p.add_argument('--target-dir',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--sdk-source',type=Path);p.add_argument('--include-auth-model-call',action='store_true',help='Explicitly allow the HTTP/OAuth app acceptance primary-model turn; no media generation');p.add_argument('--login-home',type=Path,default=Path.home()/'.codex');a=p.parse_args()
 e.pins();build,meta,_=e.validate_build(a.build);out=e.fresh(a.out);logs=out/'collector-logs';logs.mkdir()
 e.write(out/'collection.json',{'state':'collecting_not_qualified','build_binding':meta,'source_pins_sha256':e.digest(ROOT/'PINNED.json'),'started_at':time.time(),'media_generations':0})
 env=os.environ.copy();env['PYTHONPATH']=str(ROOT)+os.pathsep+str(ROOT/'tests');env['PYTHONDONTWRITEBYTECODE']='1'
 for key in list(env):
  if any(tag in key.upper() for tag in ('API_KEY','AUTH_TOKEN','ACCESS_TOKEN','PASSWORD','SECRET')):env.pop(key,None)
 cases=commands(build,out,a.target_dir.resolve(),a.sdk_source,a.include_auth_model_call,a.login_home);stop=threading.Event()
 def run(name):
  path=out/name if name.endswith('.log') else logs/(name+'.log')
  print('Starting '+name,flush=True)
  timeout=4500 if name in ('soak','full-process-soak','continuous-process-hour') else 1200
  try:
   with path.open('xb') as log:code=run_process(cases[name],cwd=ROOT,env=env,log=log,timeout=timeout,stop=stop)
   if code:raise RuntimeError(name+' failed; retained log: '+str(path))
  except BaseException:stop.set();raise
  if name=='activation-tests.log':gate.verify_activation_tests(path.read_text())
  print('Completed '+name,flush=True)
 try:
  run('capture-module')
  # These are independent workloads. Three actual hours run concurrently;
  # neither the duration nor the required hosts/load is reduced.
  with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
   hours=[pool.submit(run,name) for name in ('soak','full-process-soak','continuous-process-hour')]
   for name in cases:
    if name not in ('capture-module','soak','full-process-soak','continuous-process-hour'):run(name)
   for future in hours:future.result()
  e.write(out/'collection-result.json',{'state':'local_proofs_collected_not_qualified','binary_sha256':meta['binary_sha256'],'media_generations':0,'missing_required_phases':(['sdk-and-mcp'] if not a.sdk_source else [])+([] if a.include_auth_model_call else ['http-oauth-app'])+['original-skills','five-live-cases'],'completed_at':time.time()})
 except BaseException as ex:
  e.write(out/'collection-result.json',{'state':'failed_not_qualified','failure':str(ex),'media_generations':0});raise
if __name__=='__main__':main()
