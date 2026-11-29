from pathlib import Path
import hashlib,json,os,subprocess
import argparse,sys
sys.dont_write_bytecode=True
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from capture_harness import SOURCE
p=argparse.ArgumentParser();p.add_argument('--build',type=Path,required=True);p.add_argument('--target-dir',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
root=a.build.resolve()/'check/source/codex-rs/core';deps=a.target_dir.resolve()/'release/deps';work=a.out.resolve();work.mkdir(parents=True,exist_ok=False)
(work/'tests.rs').write_text('#[path="'+str(root/'src/usage_capture.rs')+'"]\nmod usage_capture;\n')
with (work/'tests.rs').open('a') as generated:generated.write(SOURCE)
command=['rustup','run','1.99.1','rustc','--edition=2024','-C','lto=thin','-C','embed-bitcode=yes','-C','opt-level=1','-C','codegen-units=4','--test',str(work/'tests.rs'),'-L','dependency='+str(deps),'-o',str(work/'capture-tests')]
for name in ['codex_protocol','codex_utils_path_uri','codex_shell_command','codex_extension_items','serde','serde_json','libc','tempfile','uuid']:
 files=list(deps.glob('lib'+name+'-*.rlib'))
 fingerprints=deps.parent/'.fingerprint'
 core=json.loads(max(fingerprints.glob('codex-core-*/lib-codex_core.json'),key=lambda p:p.stat().st_mtime_ns).read_text())
 needed=next(v[-1] for v in core['deps'] if v[1]==name)
 suffixes=[meta.parent.name.rsplit('-',1)[-1] for meta in fingerprints.glob('*/lib-'+name) if int.from_bytes(bytes.fromhex(meta.read_text()),'little')==needed]
 files=[file for file in files if file.stem.rsplit('-',1)[-1] in suffixes]
 if not files:raise RuntimeError('Dependency not built: '+name)
 command+=['--extern',name+'='+str(max(files,key=lambda p:p.stat().st_mtime_ns))]
out=work
(out/'harness.rs').write_text((work/'tests.rs').read_text())
env=os.environ|{'CARGO_MANIFEST_DIR':str(root),'PATH':'/opt/homebrew/bin:'+os.environ['PATH']}
inputs=[root/'src'/name for name in ['usage_capture.rs','usage_capture_tests.rs','usage_capture_limits.rs','usage_marker_capture.rs']]
frozen={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
with (out/'build.log').open('wb') as log:result=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT)
assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in frozen.items()),'Capture module inputs changed during compilation'
meta={'command':command,'exit_code':result.returncode,'source_sha256':hashlib.sha256((root/'src/usage_capture.rs').read_bytes()).hexdigest(),'tests_source_sha256':hashlib.sha256((root/'src/usage_capture_tests.rs').read_bytes()).hexdigest(),'marker_source_sha256':hashlib.sha256((root/'src/usage_marker_capture.rs').read_bytes()).hexdigest()};(out/'build.json').write_text(json.dumps(meta,indent=2))
if result.returncode:raise SystemExit(result.returncode)
with (out/'tests.log').open('wb') as log:result=subprocess.run([str(work/'capture-tests'),'usage_capture','--test-threads=4'],env=env,stdout=log,stderr=subprocess.STDOUT)
meta['tests_exit_code']=result.returncode;(out/'build.json').write_text(json.dumps(meta,indent=2));raise SystemExit(result.returncode)
