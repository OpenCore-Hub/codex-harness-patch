from pathlib import Path
import argparse,hashlib,json,os,subprocess,time,sys
for name in list(os.environ):
 if any(tag in name.upper() for tag in ['API_KEY','AUTH_TOKEN','ACCESS_TOKEN','PASSWORD','SECRET']):os.environ.pop(name,None)
p=argparse.ArgumentParser();p.add_argument('--binary',required=True);p.add_argument('--output',required=True);p.add_argument('--source',type=Path,required=True);p.add_argument('--build',type=Path,required=True);p.add_argument('--node',default='node');a=p.parse_args();binary=Path(a.binary).resolve();assert binary.is_file()
root=a.source.resolve();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
# The archived checkout intentionally excludes Git metadata. Upstream SDK
# tests require a real repository and separately assert non-Git rejection.
if not (root/'.git').exists():
 result=subprocess.run(['git','-c','init.defaultBranch=usage-test','init','--quiet',str(root)],capture_output=True,text=True)
 assert result.returncode==0,result.stderr
(out/'git-fixture.json').write_text(json.dumps({'root':str(root),'purpose':'Preserve upstream Git trust checks; no skip-git-repo-check override','initialized':(root/'.git').is_dir()},indent=2))
import shutil
node=shutil.which(a.node);assert node,'Node executable missing'
import shlex
wrapper=out/'native-loopback-only';wrapper.write_text('#!/bin/sh\nexec /usr/bin/sandbox-exec -p '+shlex.quote('(version 1)(allow default)(deny network-outbound (remote ip \"*:*\"))(allow network-outbound (remote ip \"localhost:*\"))')+' '+shlex.quote(str(binary))+' \"$@\"\n');wrapper.chmod(0o755)
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from runtime.python_toolchain import python_tools
import sdk_source_binding
source_binding=sdk_source_binding.freeze(root,a.build,out/'source-snapshot')
tools=python_tools(out/'tools')
env=os.environ|{'RUNNER_TEMP':str(out),'CODEX_EXEC_PATH':str(wrapper),'PATH':str(tools)+os.pathsep+str(Path(node).parent)+os.pathsep+os.environ['PATH'],'RUST_MIN_STACK':'33554432','NO_PROXY':'localhost,127.0.0.1,::1','no_proxy':'localhost,127.0.0.1,::1'}
jest=root/'sdk/typescript/node_modules/jest/bin/jest.js'
if not jest.is_file():jest=root/'node_modules/jest/bin/jest.js'
assert jest.is_file(),'Install the pinned workspace dependencies before SDK qualification'
command=[node,str(jest),'--runInBand','--json','--outputFile='+str(out/'test-results.json')]
start=time.time()
with (out/'tests.log').open('wb') as log:proc=subprocess.run(command,cwd=root/'sdk/typescript',env=env,stdout=log,stderr=subprocess.STDOUT)
sdk_source_binding.verify(root,source_binding)
(out/'runner.json').write_text(json.dumps({'command':command,'exit_code':proc.returncode,'binary_sha256':hashlib.file_digest(binary.open('rb'),'sha256').hexdigest(),'seconds':time.time()-start,'python_executable':str(Path(sys.executable).absolute()),'source_binding':source_binding},indent=2));raise SystemExit(proc.returncode)
