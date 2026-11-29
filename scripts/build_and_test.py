#!/usr/bin/env python3
"""Build CLI/helper from pinned source and run local, unmetered regressions."""
from pathlib import Path
import argparse,json,os,subprocess,sys,time
sys.dont_write_bytecode=True
if sys.version_info<(3,12) or sys.flags.optimize:raise SystemExit('Normal Python 3.12+ is required')
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import engine as e
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--out',type=Path,required=True)
p.add_argument('--source-mode',choices=['bundled','git'],default='bundled')
p.add_argument('--git-cache',type=Path)
p.add_argument('--target-dir',type=Path)
p.add_argument('--verified-source',type=Path)
p.add_argument('--offline',action='store_true')
p.add_argument('--jobs',type=int,default=4)
a=p.parse_args();out=e.fresh(a.out);(out/'logs').mkdir();steps=[]
def run(name,command):
 print(name,flush=True);start=time.time()
 with (out/'logs'/(name+'.log')).open('wb') as log:r=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
 steps.append({'name':name,'returncode':r.returncode,'seconds':time.time()-start})
 if r.returncode:raise RuntimeError(name+' failed; see '+str(out/'logs'/(name+'.log')))
try:
 run('source-integrity',[sys.executable,'-B',str(ROOT/'verify_release.py')])
 run('maintenance-regression',[sys.executable,'-B','-m','unittest','discover','-s','tests','-v'])
 command=[sys.executable,'-B',str(ROOT/'maintain.py'),'build','--out',str(out/'build'),'--source-mode',a.source_mode,'--jobs',str(a.jobs)]
 for name,value in [('git-cache',a.git_cache),('target-dir',a.target_dir),('verified-source',a.verified_source)]:
  if value is not None:command+=['--'+name,str(value)]
 if a.offline:command+=['--offline']
 run('native-build-and-six-release-suites',command)
 record=e.read(out/'build/build.json')
 run('native-schema-and-signatures',[sys.executable,'-B',str(ROOT/'scripts/check_native_release.py'),'--build',str(out/'build'),'--out',str(out/'native-regression')])
 home=out/'smoke-home';home.mkdir(mode=0o700)
 run('usage-transports-history-restart',[sys.executable,'-B',str(ROOT/'runtime/smoke.py'),'--binary',str(out/'build/bin/codex'),'--home',str(home),'--sdk',str(ROOT/'sdk/usage_reporter.py'),'--expected-sha',record['binary_sha256'],'--out',str(out/'usage-smoke')])
 result={'passed':True,'release_tag':record['release_id'],'binary_sha256':record['binary_sha256'],'helper_sha256':record['helper_sha256'],'source_mode':a.source_mode,'cli':str(out/'build/bin/codex'),'helper':str(out/'build/bin/codex-code-mode-host'),'steps':steps,'provider_generations':0,'production_qualified':False,'note':'Local regression passed; fresh live and complete production evidence remain mandatory for promotion/install'}
 e.write(out/'result.json',result);print(json.dumps(result,indent=2))
except Exception as ex:
 e.write(out/'result.json',{'passed':False,'steps':steps,'failure':str(ex),'production_qualified':False});raise
