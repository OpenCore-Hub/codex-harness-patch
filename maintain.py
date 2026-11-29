#!/usr/bin/env python3
"""Fail-closed maintenance of version-pinned Codex usage adapters."""
import argparse,json,sys
sys.dont_write_bytecode=True
if sys.version_info < (3,12):
 print("{\"state\":\"failed_not_verified\",\"code\":\"UNSUPPORTED_PYTHON\",\"message\":\"Python 3.12+ is required\"}");raise SystemExit(2)
if sys.flags.optimize:
 print(json.dumps({'state':'failed','code':'PYTHON_OPTIMIZATION_FORBIDDEN','message':'Evidence assertions require normal Python; -O/PYTHONOPTIMIZE is rejected.'}));raise SystemExit(2)
from pathlib import Path
import engine as e
p=argparse.ArgumentParser(description=__doc__);commands=p.add_subparsers(dest='cmd',required=True)
x=commands.add_parser('detect');x.add_argument('--binary',type=Path);x.add_argument('--repo',type=Path);x.add_argument('--ref',default='HEAD')
x=commands.add_parser('candidate');x.add_argument('--repo',type=Path,required=True);x.add_argument('--ref',required=True);x.add_argument('--patch',type=Path,required=True);x.add_argument('--toolchain');x.add_argument('--out',type=Path,required=True)
x=commands.add_parser('check');x.add_argument('--adapter',type=Path);x.add_argument('--repo',type=Path);x.add_argument('--ref',default='HEAD');x.add_argument('--out',type=Path,required=True)
x=commands.add_parser('build');x.add_argument('--adapter',type=Path,default=e.ROOT/'adapter.json');x.add_argument('--out',type=Path,required=True);x.add_argument('--target-dir',type=Path);x.add_argument('--verified-source',type=Path);x.add_argument('--offline',action='store_true');x.add_argument('--jobs',type=int,default=4)
x=commands.add_parser('live');x.add_argument('--build',type=Path,required=True);x.add_argument('--out',type=Path,required=True);x.add_argument('--credential-file',type=Path,required=True);x.add_argument('--upstream-proxy');x.add_argument('--mitmproxy-confdir',type=Path);x.add_argument('--harness-model',default='gpt-6.1-sol');x.add_argument('--proxy-port',type=int,default=18891);x.add_argument('--login-home',type=Path)
x=commands.add_parser('status');x.add_argument('--build',type=Path);x.add_argument('--live',type=Path);x.add_argument('--production',type=Path)
x=commands.add_parser('install');x.add_argument('--root',type=Path);x.add_argument('--build',type=Path)
x=commands.add_parser('smoke');x.add_argument('--binary',type=Path);x.add_argument('--out',type=Path,required=True)
x=commands.add_parser('seal-production');x.add_argument('--build',type=Path,required=True);x.add_argument('--evidence',type=Path,required=True)
x=commands.add_parser('assemble');x.add_argument('--build',type=Path,required=True);x.add_argument('--live',type=Path,required=True);x.add_argument('--out',type=Path,required=True)
x=commands.add_parser('promote');x.add_argument('--production',type=Path,required=True);x.add_argument('--build',type=Path,required=True);x.add_argument('--live',type=Path,required=True);x.add_argument('--out',type=Path,default=None)
commands.add_parser('versions')
for command_name in ('check','build'):
 x=commands.choices[command_name]
 x.add_argument('--source-mode',choices=['bundled','git'],default='bundled',help='Pinned upstream source: bundled archive (default) or official Git clone/fetch')
 x.add_argument('--git-cache',type=Path,help='Reusable bare repository cache; requires --source-mode git')
a=p.parse_args()
try:
 with e.transaction.locked(e.ROOT):
  if a.cmd=='detect':
   r=e.detect(a.binary,a.repo,a.ref)
  elif a.cmd=='versions':r=e.versions()
  elif a.cmd=='candidate':r=e.candidate(a.repo,a.ref,a.patch,a.out,a.toolchain)
  elif a.cmd=='check':
   adapter=e.select_adapter(a.repo,a.ref,a.adapter) if a.repo else (a.adapter or e.ROOT/'adapter.json');r=e.checked(adapter,a.out,a.source_mode,a.git_cache)
  elif a.cmd=='build':r=e.build(a.adapter,a.out,a.target_dir,a.verified_source,a.offline,a.jobs,a.source_mode,a.git_cache)
  elif a.cmd=='live':r=e.live(a.build,a.out,a.credential_file,a.upstream_proxy,a.mitmproxy_confdir,a.harness_model,a.proxy_port,a.login_home)
  elif a.cmd=='status':r=e.status(a.build,a.live,a.production)
  elif a.cmd=='install':r=e.install(a.root,a.build)
  elif a.cmd=='smoke':r=e.smoke(a.out,a.binary)
  elif a.cmd=='seal-production':r=e.seal_production(a.build,a.evidence)
  elif a.cmd=='assemble':r=e.assemble_release(a.build,a.live,a.out)
  else:r=e.promote(a.build,a.live,a.out,a.production)
  print(json.dumps(r,indent=2,ensure_ascii=False))
  if a.cmd=='status' and r['state']=='built_not_live_verified':raise SystemExit(2)
except e.Failure as ex:
 print(json.dumps({'state':'failed_not_verified','code':ex.code,'message':str(ex),'details':ex.details},indent=2,ensure_ascii=False));raise SystemExit(2)
except TimeoutError as ex:
 print(json.dumps({'state':'failed_not_verified','code':'MAINTENANCE_BUSY','message':str(ex)},indent=2));raise SystemExit(2)
except (OSError,ValueError,KeyError,TypeError,AssertionError) as ex:
 print(json.dumps({'state':'failed_not_verified','code':'INVALID_OR_UNSUPPORTED_INPUT','message':str(ex)},indent=2,ensure_ascii=False));raise SystemExit(2)

except Exception as ex:
 print(json.dumps({'state':'failed_not_verified','code':'UNEXPECTED_FAILURE','message':str(ex)},indent=2,ensure_ascii=False));raise SystemExit(2)
