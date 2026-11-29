"""Compare actual native schema exports and signed bytes with checked release inputs."""
from pathlib import Path
import argparse,hashlib,json,subprocess,sys,shutil
p=argparse.ArgumentParser();p.add_argument('--build',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
if sys.flags.optimize:raise SystemExit('Python optimization is forbidden')
build=a.build.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.file_digest(p.open('rb'),'sha256').hexdigest()
record=json.loads((build/'build.json').read_text());binary=build/'bin/codex';helper=binary.with_name('codex-code-mode-host')
assert sha(binary)==record['binary_sha256'] and sha(helper)==record['helper_sha256']
steps=[]
def run(label,cmd):
 r=subprocess.run(cmd,capture_output=True);(out/(label+'.stdout.log')).write_bytes(r.stdout);(out/(label+'.stderr.log')).write_bytes(r.stderr);assert r.returncode==0,label;steps.append({'step':label,'exit_code':r.returncode})
for label,cmd in [('cli-signature',['codesign','--verify','--strict',str(binary)]),('helper-signature',['codesign','--verify','--strict',str(helper)]),('version',[str(binary),'--version'])]:run(label,cmd)
source=build/'check/source/codex-rs/app-server-protocol/schema'
profiles={}
for profile in ['stable','experimental']:
 destination=out/('schema-'+profile)
 cmd=[str(binary),'app-server','generate-json-schema','--out',str(destination)]
 if profile=='experimental':cmd.append('--experimental')
 run('schema-'+profile,cmd)
 actual={str(p.relative_to(destination)):sha(p) for p in destination.rglob('*') if p.is_file()}
 archive=source/'precomputed'/('app-server-exports-'+profile+'.json.zst')
 exports=json.loads(subprocess.check_output([shutil.which('zstd') or 'zstd','-dc',str(archive)]))['json_schema']
 expected={name:hashlib.sha256(contents.encode()).hexdigest() for name,contents in exports.items()}
 assert actual==expected,{'profile':profile,'changed':[p for p in actual if expected.get(p)!=actual[p]],'missing':list(expected.keys()-actual.keys())}
 if profile=='stable':
  committed={str(p.relative_to(source/'json')):sha(p) for p in (source/'json').rglob('*') if p.is_file()}
  assert actual==committed,{'stable_committed_schema_mismatch':True}
 (out/(profile+'-inventory.json')).write_text(json.dumps({'actual':actual,'expected':expected},indent=2))
 profiles[profile]={'files_compared':len(actual),'precomputed_sha256':sha(archive),'exact_file_set_and_bytes':True}
result={'passed':True,'binary_sha256':sha(binary),'helper_sha256':sha(helper),'schema_files_compared':sum(v['files_compared'] for v in profiles.values()),'profiles':profiles,'actual_native_schema_matches_checked_source':True,'steps':steps,'provider_generations':0}
(out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
