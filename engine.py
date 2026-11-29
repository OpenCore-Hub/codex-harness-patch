"""Maintain only the exact latest Codex release and current opaque usage contract."""
from pathlib import Path
import transaction
from contextlib import nullcontext
import production_gate
import release_provenance
import source_fetch
import build_dependencies
import copy,datetime,hashlib,importlib.util,json,os,platform,re,shutil,stat,subprocess,sys,tarfile,time,tomllib,uuid
ROOT=Path(__file__).resolve().parent
CASES=['native-imagegen','image-mcp','image-dynamic','video-mcp','video-dynamic']
ROLES={'api-client','native-imagegen','app-server-protocol','raw-usage-protocol','mcp-client','core-usage'}
DEFAULT_ROOT=Path.home()/'.local/share/codex-usage'
TEST_RESULT=re.compile(r'test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored;')
class Failure(Exception):
 def __init__(self,code,message,**details):self.code=code;self.details=details;super().__init__(message)

def need(ok,code,message,**details):
 if not ok:raise Failure(code,message,**details)

def digest(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()

def canonical(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def read(p):return json.loads(Path(p).read_text())

def write(p,obj):transaction.atomic_bytes(Path(p),(json.dumps(obj,indent=2,ensure_ascii=False)+'\n').encode())

def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()

def fresh(p):
 p=Path(p).resolve();need(not p.is_relative_to(ROOT.resolve()),'OUTPUT_IN_SOURCE_PROJECT','Build and acceptance outputs must be outside the source project',path=str(p));need(not p.exists(),'OUTPUT_EXISTS','Output must be a new directory',path=str(p));p.mkdir(parents=True);return p

def command(argv,cwd=None,env=None):return subprocess.run([str(x) for x in argv],cwd=cwd,env=env,capture_output=True,text=True)

def relative(root,name):
 p=(Path(root)/name).resolve();need(p.is_relative_to(Path(root).resolve()),'INVALID_PATH','Path escapes its root',path=name);return p

def snapshot(path,out):
 p,a=load_adapter(path);out.mkdir()
 names={'source':'source.tar.gz','patch':'usage.patch'}
 for role,name in names.items():
  shutil.copy2((p.parent/a['assets'][role]['path']).resolve(),out/name);need(digest(out/name)==a['assets'][role]['sha256'],'ASSET_CHANGED_DURING_COPY','Asset changed while snapshotting',role=role);a['assets'][role]['path']=name
 write(out/'adapter.json',a);return out/'adapter.json',a

def source_version(source):
 try:return tomllib.loads((source/'codex-rs/Cargo.toml').read_text())['workspace']['package']['version']
 except (OSError,KeyError,tomllib.TOMLDecodeError):raise Failure('SOURCE_LAYOUT','Cannot read pinned source workspace version')

def version_of(binary):
 r=command([Path(binary).resolve(),'--version']);need(r.returncode==0,'VERSION_COMMAND_FAILED','Binary --version failed',stderr=r.stderr[-1500:])
 matches=re.findall(r'\bcodex(?:-cli)?\s+(\d[^\s]*)',r.stdout)
 need(len(matches)==1,'VERSION_FORMAT','Unrecognized version output',stdout=r.stdout[-1500:]);return matches[0],r.stdout.strip()

def git_commit(repo,ref):
 need(not ref.startswith('-'),'INVALID_REF','Git ref must not start with an option')
 r=command(['git','rev-parse','--verify',ref+'^{commit}'],cwd=repo);need(r.returncode==0,'REF_NOT_FOUND','Cannot resolve exact source commit',stderr=r.stderr[-1500:]);return r.stdout.strip()

def external_lock(source):
 obj=tomllib.loads((source/'codex-rs/Cargo.lock').read_text());return sorted((v['name'],v['version'],v.get('source'),v.get('checksum')) for v in obj['package'] if v.get('source'))

def tree_manifest(source):
 return {str(p.relative_to(source)):digest(p) for p in sorted(source.rglob('*')) if p.is_file()}

def verified_source(expected,manifest,actual):
 actual=Path(actual).resolve();expected=Path(expected).resolve()
 # No suffix allowlist: build scripts can consume proto, include and hidden files.
 entries=set()
 for path in actual.rglob('*'):
  # Inspect the node itself: is_file() follows links and omits FIFOs/devices.
  mode=path.lstat().st_mode;rel=str(path.relative_to(actual))
  need(stat.S_ISDIR(mode) or stat.S_ISREG(mode) or stat.S_ISLNK(mode),'UNSUPPORTED_SOURCE_NODE','Cached source contains an unsupported filesystem node',path=rel)
  if not stat.S_ISDIR(mode):entries.add(rel)
 extra=sorted(entries-set(manifest))
 need(not extra,'EXTRA_BUILD_INPUT','Untracked inputs in cached source',paths=extra[:30])
 for rel,h in manifest.items():
  path=actual/rel;original=expected/rel
  need(path.is_file() and digest(path)==h,'SOURCE_CHANGED','Cached build source differs from checked source',path=rel)
  need(path.is_symlink()==original.is_symlink() and (not path.is_symlink() or path.readlink()==original.readlink()),'SOURCE_CHANGED','Cached source link differs from checked source',path=rel)
  need(path.stat().st_mode&0o111==original.stat().st_mode&0o111,'SOURCE_CHANGED','Cached source executable mode differs',path=rel)
 return actual

def cargo_executables(log,target):
 # Cargo reports the executable actually produced, including configured triples.
 # Never infer output paths from a reusable target directory's stale contents.
 target=Path(target).resolve();found={name:set() for name in ['codex','codex-code-mode-host']}
 with Path(log).open() as stream:
  for line in stream:
   try:record=json.loads(line)
   except ValueError:continue
   if not isinstance(record,dict) or record.get('reason')!='compiler-artifact':continue
   artifact=record.get('target',{});name=artifact.get('name')
   if name in found and artifact.get('kind')==['bin'] and record.get('executable'):
    path=Path(record['executable'])
    need(path.is_absolute() and path.resolve().is_relative_to(target) and path.is_file() and not path.is_symlink() and os.access(path,os.X_OK),'BUILD_OUTPUT_INVALID','Cargo executable must be an executable file inside this target directory',name=name,path=str(path))
    found[name].add(path.resolve())
 need(all(len(paths)==1 for paths in found.values()),'BUILD_OUTPUT_MISSING_OR_AMBIGUOUS','Cargo must report exactly one executable per shipped binary',outputs={k:sorted(map(str,v)) for k,v in found.items()})
 return {name:next(iter(paths)) for name,paths in found.items()}

def test_counts(text):
 need('test result: FAILED.' not in text,'EMPTY_OR_FAILED_TEST_SUITE','A failed test suite cannot be hidden by another passing result')
 matches=TEST_RESULT.findall(text);need(bool(matches),'TEST_RESULT_MISSING','No successful test result found')
 passed=sum(int(x[0]) for x in matches);failed=sum(int(x[1]) for x in matches)
 need(passed>0 and failed==0,'EMPTY_OR_FAILED_TEST_SUITE','Zero matching tests do not validate an adapter',passed=passed,failed=failed)
 return {'passed':passed,'failed':failed,'ignored':sum(int(x[2]) for x in matches)}

def files_receipt(root):return {str(p.relative_to(root)):digest(p) for p in sorted(root.rglob('*')) if p.is_file() and p!=root/'live.json'}

def verify_inventory(package):
 package=Path(package).resolve();manifest=read(package/'release-manifest.json')
 paths=[v['path'] for v in manifest['files']]
 need(len(paths)==len(set(paths)) and 'release-manifest.json' not in paths,'RELEASE_FILE_SET_CHANGED','Duplicate or self-referencing release inventory')
 need(not any(p.is_symlink() for p in package.rglob('*')),'RELEASE_FILE_SET_CHANGED','Release symlinks are not supported')
 actual={str(p.relative_to(package)) for p in package.rglob('*') if p.is_file()}
 need(actual==set(paths)|{'release-manifest.json'},'RELEASE_FILE_SET_CHANGED','Unexpected or missing release file')
 for row in manifest['files']:
  path=relative(package,row['path']);need(path.stat().st_size==row['bytes'] and digest(path)==row['sha256'],'RELEASE_HASH_CHANGED','Release file changed',path=row['path'])
 need(all(os.access(package/'bin/macos-arm64'/name,os.X_OK) for name in ['codex','codex-code-mode-host']),'RELEASE_NOT_EXECUTABLE','CLI and helper must both be executable')
 try:release_provenance.verify(package,manifest)
 except (OSError,ValueError,KeyError,TypeError) as ex:raise Failure('RELEASE_METADATA_MISMATCH',str(ex))
 return manifest

_PINNED=False
def pins():
 global _PINNED
 if not _PINNED:
  need(not (ROOT/'registry').exists() and not (ROOT/'baseline').exists(),'LEGACY_LAYOUT','Source repository must not contain binary registries or historical evidence')
  p=read(ROOT/'PINNED.json')
  for rel,h in p['files'].items():need(digest(relative(ROOT,rel))==h,'PIN_MISMATCH','Pinned current maintenance input changed',path=rel)
  core={v.name for v in ROOT.glob('*.py')}
  need(core=={v for v in p['files'] if '/' not in v and v.endswith('.py')},'PIN_MISMATCH','Unexpected or missing maintenance module')
  runtime={str(v.relative_to(ROOT)) for v in (ROOT/'runtime').glob('*.py')}
  need(runtime=={v for v in p['files'] if v.startswith('runtime/')},'PIN_MISMATCH','Unexpected or missing runtime module')
  _PINNED=True
 return ROOT/'runtime'
def adapter_id(a):
 x=copy.deepcopy(a);x.pop('release_id',None)
 for v in x['assets'].values():v.pop('path',None)
 return canonical(x)
def load_adapter(path):
 pins();p=Path(path).resolve();a=read(p);current=read(ROOT/'CURRENT.json')
 need(a.get('format')==3 and a.get('live_contract')=='opaque-json-usage.v1','ADAPTER_FORMAT','Only the current opaque JSON contract is supported')
 need(a.get('version')==current['version'] and a.get('base_commit')==current['base_commit'],'UNSUPPORTED_SOURCE','Only the pinned latest source is maintained')
 need(a.get('release_id')==current['release_id'],'UNSUPPORTED_SOURCE','Only the exact current release identity is maintained')
 need(a.get('text_marker')=='CODEX_EXTERNAL_MODEL_USAGE_V1=' and a.get('mcp_structured_key')=='codex_external_model_usage_v2','REPORTER_CONTRACT','Current marker/structured-content contract required')
 need(a.get('required_cases')==CASES,'INCOMPLETE_MATRIX','All five real-call cases are mandatory')
 need(a.get('rust_toolchain')==current['rust_toolchain'] and a.get('helper_declared_version')==a['version'],'HELPER_VERSION_MISMATCH','Exact current toolchain and helper version required')
 need({t.get('role') for t in a.get('tests',[])}==ROLES and len(a['tests'])==len(ROLES),'TEST_RECIPE','All current test roles are mandatory')
 need(a['tests']==current['tests'],'TEST_RECIPE','Current exact test recipes are mandatory')
 need(a.get('schema_path')==current['schema_path'] and a.get('reporter_path')==current['reporter_path'],'REPORTER_CONTRACT','Current exact schema/parser paths required')
 for t in a['tests']:need(t.get('args',[None])[0]=='test' and '--lib' in t['args'] and '--release' in t['args'],'TEST_RECIPE','Release-profile library tests required')
 need(a.get('build_args')==current['build_args'],'BUILD_RECIPE','Current exact release build recipe required')
 args=a.get('build_args',[]);need(args[:2]==['build','--release'] and any(args[i:i+2]==['--bin','codex'] for i in range(len(args))) and not any(v in args for v in ['--help','--version','--lib','--manifest-path','--target-dir']),'BUILD_RECIPE','Build recipe must compile the current release CLI')
 need(set(a['assets'])=={'source','patch'},'ASSET_MISMATCH','Source-only adapter must contain only source and patch assets')
 for role in ['source','patch']:
  v=a['assets'][role];f=(p.parent/v['path']).resolve();need(f.is_file() and digest(f)==v['sha256'],'ASSET_MISMATCH','Current adapter asset changed',role=role)
  need(v['sha256']==current['asset_hashes'][role],'UNSUPPORTED_ASSET','Only the current exact source/patch/helper is maintained',role=role)
 with tarfile.open((p.parent/a['assets']['source']['path']).resolve()) as t:need(t.pax_headers.get('comment')==a['base_commit'],'SOURCE_COMMIT_MISMATCH','Source archive is not the exact pinned Git commit')
 return p,a
def registry_paths():return [ROOT/'adapter.json']
def registry_root():
 base=Path(os.environ.get('CODEX_HARNESS_STATE',str(Path.home()/'.local/state/codex-harness-patch'))).expanduser().resolve()
 need(not base.is_relative_to(ROOT.resolve()),'INVALID_STATE_ROOT','Binary registries and evidence must remain outside the source project')
 return base/read(ROOT/'CURRENT.json')['release_id']/'latest'
def select_adapter(repo,ref,explicit=None):
 p,a=load_adapter(explicit or registry_paths()[0]);need(git_commit(repo,ref)==a['base_commit'],'UNREGISTERED_COMMIT','Only the current exact source commit is supported');return p
def candidate(repo,ref,patch,out,toolchain=None):
 pins();p,a=load_adapter(registry_paths()[0]);commit=git_commit(repo,ref)
 need(commit==a['base_commit'],'UNSUPPORTED_SOURCE','Update the single latest adapter explicitly before maintaining another source revision')
 need(toolchain is None or toolchain==a['rust_toolchain'],'HELPER_VERSION_MISMATCH','Current helper/toolchain required')
 need(digest(patch)==a['assets']['patch']['sha256'],'UNSUPPORTED_ASSET','Current exact patch is required; helper must be built from source')
 out=fresh(out)
 with (out/'source.tar.gz').open('wb') as f:r=subprocess.run(['git','archive','--format=tar.gz',commit],cwd=repo,stdout=f,stderr=subprocess.PIPE)
 need(r.returncode==0,'ARCHIVE_FAILED','Cannot snapshot the exact current Git object')
 for role,src,name in [('patch',patch,'usage.patch')]:shutil.copy2(src,out/name)
 # Git archive compressor bytes need not match; use the verified pinned archive.
 shutil.copy2((p.parent/a['assets']['source']['path']).resolve(),out/'source.tar.gz')
 for role,name in [('source','source.tar.gz'),('patch','usage.patch')]:a['assets'][role]['path']=name
 write(out/'adapter.json',a);load_adapter(out/'adapter.json')
 return {'state':'candidate_created','adapter':str(out/'adapter.json'),'adapter_id':adapter_id(a),'version':a['version'],'base_commit':commit,'compatibility':'unverified'}
def contracts(source,a):
 obj=read(relative(source,a['schema_path']));found={k:[] for k in ['commandExecution','mcpToolCall','dynamicToolCall','imageGeneration']}
 def visit(v):
  if isinstance(v,dict):
   props=v.get('properties',{});tag=props.get('type',{});names=[tag.get('const')]+tag.get('enum',[])
   for name in names:
    if name in found:
     usage=props.get('usage');valid='usage' in props and 'usage' not in v.get('required',[])
     if name!='imageGeneration':valid=valid and isinstance(usage,dict) and ('array' in usage.get('type',[]) if isinstance(usage.get('type'),list) else usage.get('type')=='array') and (usage.get('items') is True or usage.get('items')=={}) and not any(k in usage for k in ['minItems','maxItems'])
     else:valid=valid and (usage is True or isinstance(usage,dict) and not (set(usage)-{'description','title'}))
     found[name].append(valid)
   for x in v.values():visit(x)
  elif isinstance(v,list):
   for x in v:visit(x)
 visit(obj);need(all(v and all(v) for v in found.values()),'SCHEMA_CONTRACT','All four completed item variants require optional raw usage',found=found)
 text=relative(source,a['reporter_path']).read_text()
 need(re.search(r'pub const TOOL_USAGE_PREFIX:\s*&str\s*=\s*"CODEX_EXTERNAL_MODEL_USAGE_V1="',text) is not None and 'value.get("codex_external_model_usage_v2")' in text and 'ToolUsage(pub Vec<Value>)' in text,'REPORTER_CONTRACT','Current opaque report parser missing')
 return {'structural_only':True,'optional_usage_variants':list(found),'text_marker':a['text_marker'],'mcp_structured_key':a['mcp_structured_key'],'does_not_prove_runtime_compatibility':True}
def checked(adapter,out,source_mode="bundled",git_cache=None):
 need(git_cache is None or not Path(git_cache).resolve().is_relative_to(ROOT.resolve()),'OUTPUT_IN_SOURCE_PROJECT','Git cache must stay outside the source project')
 out=fresh(out);ap,a=snapshot(adapter,out/'adapter');source=out/'source';source.mkdir()
 try:archive,acquisition=source_fetch.acquire(source_mode,ap.parent/'source.tar.gz',a['base_commit'],out/'fetched-source.tar',git_cache)
 except source_fetch.SourceError as ex:raise Failure(ex.code,str(ex)) from None
 write(out/'source-acquisition.json',acquisition)
 with tarfile.open(archive) as t:t.extractall(source,filter='data')
 need(source_version(source)==a['version'],'SOURCE_VERSION_MISMATCH','Pinned source version differs')
 before=external_lock(source)
 baselines={name:digest(source/'scripts/mcp_conformance'/name) for name in ['regression-baseline-v1.json','review-regression-baseline-v1.json']}
 for args in [['git','apply','--check',str(ap.parent/'usage.patch')],['git','apply',str(ap.parent/'usage.patch')]]:
  r=command(args,cwd=source);need(r.returncode==0,'PATCH_REJECTED','Current complete patch does not apply cleanly',stderr=r.stderr[-3000:])
 need(source_version(source)==a['version'] and external_lock(source)==before,'PATCH_DEPENDENCIES_CHANGED','Current patch must preserve upstream version and external dependency identities')
 need(all(digest(source/'scripts/mcp_conformance'/name)==h for name,h in baselines.items()),'MCP_BASELINE_CHANGED','The complete patch must not alter either official MCP baseline')
 need(digest(ROOT/'sdk/usage_reporter.py')==digest(source/'sdk/python/src/openai_codex/usage_reporter.py'),'SDK_CHANGED','Standalone SDK differs from the current patched source')
 contract=contracts(source,a);write(out/'source-files.json',tree_manifest(source))
 r={'state':'adaptation_checked','adapter_id':adapter_id(a),'version':a['version'],'base_commit':a['base_commit'],'source_manifest_sha256':digest(out/'source-files.json'),'source_acquisition':acquisition,'contracts':contract,'compatibility':'not_live_verified'};write(out/'check.json',r);return r
def build(adapter,out,target_dir=None,cached_source=None,offline=False,jobs=4,source_mode="bundled",git_cache=None):
 need(target_dir is None or not Path(target_dir).resolve().is_relative_to(ROOT.resolve()),'OUTPUT_IN_SOURCE_PROJECT','Cargo target cache must stay outside the source project')
 # The final macOS link materializes thousands of objects. Reject low space
 # before creating a build or invoking Cargo; an ENOSPC attempt is not evidence.
 for requested in [Path(out).resolve().parent,Path(target_dir).resolve() if target_dir else Path(out).resolve().parent]:
  volume=requested
  while not volume.exists():volume=volume.parent
  available=shutil.disk_usage(volume).free;required=12*1024*1024*1024
  need(available>=required,'INSUFFICIENT_BUILD_SPACE','At least 12 GiB of free build space is required before compilation',path=str(volume),available_bytes=available,required_bytes=required)
 need(not (offline and source_mode=='git'),'SOURCE_OPTIONS_INVALID','--offline forbids Git network acquisition; select bundled mode')
 out=fresh(out);checked(adapter,out/'check',source_mode,git_cache);ap,a=load_adapter(out/'check/adapter/adapter.json');files=read(out/'check/source-files.json')
 source=verified_source(out/'check/source',files,cached_source) if cached_source else out/'check/source'
 logs=out/'logs';logs.mkdir();env=os.environ.copy();env.pop('PYTHONOPTIMIZE',None);target=Path(target_dir).resolve() if target_dir else out/'target'
 env.update(CARGO_TARGET_DIR=str(target),CARGO_BUILD_JOBS=str(jobs),CARGO_INCREMENTAL='0')
 try:overrides,dependencies=build_dependencies.prepare(source,ROOT,offline)
 except build_dependencies.DependencyError as ex:raise Failure(ex.code,str(ex)) from None
 for flag in ['V8_FROM_SOURCE','RUSTY_V8_SKIP_DOWNLOAD','DOCS_RS']:env.pop(flag,None)
 env.update(overrides);write(out/'dependency-inputs.json',dependencies)

 # Local HTTP/OAuth fixtures must not be forwarded to a developer's proxy.
 bypass=','.join(v for v in [env.get('NO_PROXY',''),env.get('no_proxy',''),'localhost','127.0.0.1','::1'] if v)
 env.update(NO_PROXY=bypass,no_proxy=bypass)
 def run(label,args):
  argv=['rustup','run',a['rust_toolchain'],'cargo',args[0],'--locked',*(['--offline'] if offline else []),*args[1:]]
  with (logs/(label+'.log')).open('wb') as f:r=subprocess.run(argv,cwd=source/'codex-rs',env=env,stdout=f,stderr=subprocess.STDOUT)
  need(r.returncode==0,'BUILD_STEP_FAILED','Current build/test step failed',step=label,log=str(logs/(label+'.log')));return logs/(label+'.log')
 run('metadata',['metadata','--no-deps','--format-version','1']);tests=[]
 for t in a['tests']:
  log=run(t['role'],t['args']);tests.append({'role':t['role'],'args':t['args'],'log':str(log.relative_to(out)),'sha256':digest(log),**test_counts(log.read_text())})
 log=run('cli-build',a['build_args']+['--message-format=json-render-diagnostics']);executables=cargo_executables(log,target);verified_source(out/'check/source',files,source);bindir=out/'bin';bindir.mkdir();# CLI and helper are both compiled by the same pinned Cargo recipe.
 for name in ['codex','codex-code-mode-host']:
  shutil.copy2(executables[name],bindir/name);(bindir/name).chmod(0o755)
 need(platform.system()=='Darwin' and platform.machine()=='arm64','UNSUPPORTED_PLATFORM','Only the current macOS arm64 release is maintained')
 for name in ['codex','codex-code-mode-host']:
  r=command(['codesign','--force','--sign','-',bindir/name]);need(r.returncode==0,'SIGNING_FAILED','Cannot ad-hoc sign source-built executable',name=name)
 for name in ['codex','codex-code-mode-host']:need(command(['codesign','--verify','--strict',bindir/name]).returncode==0,'SIGNING_FAILED','CLI/helper signature invalid')
 version,_=version_of(bindir/'codex');need(version==a['version'],'BINARY_VERSION_MISMATCH','Built binary version differs')
 receipt={'state':'built_not_live_verified','created_at':now(),'adapter_id':adapter_id(a),'version':version,'release_id':a['release_id'],'base_commit':a['base_commit'],'patch_sha256':a['assets']['patch']['sha256'],'source_manifest_sha256':digest(out/'check/source-files.json'),'binary_sha256':digest(bindir/'codex'),'helper_sha256':digest(bindir/'codex-code-mode-host'),'tests':tests,'build_log_sha256':digest(log),'compatibility':'not_live_verified'}
 write(out/'build.json',receipt);return receipt
def validate_build(out):
 out=Path(out).resolve();r=read(out/'build.json');_,a=load_adapter(out/'check/adapter/adapter.json')
 need(r.get('state')=='built_not_live_verified' and r.get('adapter_id')==adapter_id(a) and r.get('base_commit')==a['base_commit'] and r.get('version')==a['version'],'BUILD_BINDING_CHANGED','Build does not match the current adapter')
 need(digest(out/'bin/codex')==r['binary_sha256'] and digest(out/'bin/codex-code-mode-host')==r['helper_sha256'],'BUILD_ARTIFACT_CHANGED','CLI/helper bytes changed')
 need(all(os.access(out/'bin'/name,os.X_OK) for name in ['codex','codex-code-mode-host']),'BUILD_ARTIFACT_NOT_EXECUTABLE','Built CLI and helper must both be executable')
 need(r['patch_sha256']==a['assets']['patch']['sha256'] and digest(out/'check/source-files.json')==r['source_manifest_sha256'],'BUILD_BINDING_CHANGED','Patch/source manifest changed')
 need(digest(out/'logs/cli-build.log')==r['build_log_sha256'],'BUILD_LOG_CHANGED','Build log changed')
 need(len(r.get('tests',[]))==len(a['tests']),'TEST_BINDING_CHANGED','Missing test role')
 for t,recipe in zip(r['tests'],a['tests']):
  log=relative(out,t['log']);need(digest(log)==t['sha256'] and t['args']==recipe['args'] and t['role']==recipe['role'],'TEST_BINDING_CHANGED','Test evidence changed');counts=test_counts(log.read_text());need(all(t[k]==counts[k] for k in counts),'TEST_BINDING_CHANGED','Test counts changed')
 need(version_of(out/'bin/codex')[0]==r['version'],'BINARY_VERSION_MISMATCH','Binary version changed');return out,r,a
def evidence_module():
 pins();p=ROOT/'runtime/evidence_lib.py';spec=importlib.util.spec_from_file_location('current_usage_evidence',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def validate_live(build_dir,live_dir):
 build_dir,b,a=validate_build(build_dir);out=Path(live_dir).resolve();r=read(out/'live.json')
 need(r.get('state')=='live_verified' and r.get('required_cases')==CASES,'LIVE_INCOMPLETE','Five fresh cases are mandatory')
 need(r.get('driver_sha256')==digest(ROOT/'runtime/live_entry.py') and r.get('evidence_verifier_sha256')==digest(ROOT/'runtime/evidence_lib.py'),'LIVE_DRIVER_CHANGED','Only the current driver/verifier pair is accepted')
 need(r.get('build_binding')==canonical(b),'LIVE_BINDING_CHANGED','Live evidence belongs to another exact build')
 need(set(r.get('evidence_files',{}))==set(files_receipt(out)),'LIVE_EVIDENCE_CHANGED','Unexpected or missing live file')
 for rel,h in r['evidence_files'].items():need(digest(relative(out,rel))==h,'LIVE_EVIDENCE_CHANGED','Live evidence changed',path=rel)
 need([v.get('case') for v in r.get('steps',[])]==CASES,'LIVE_INCOMPLETE','Missing, duplicate or reordered real case')
 m=evidence_module();results=[]
 for step in r['steps']:
  case=step['case'];root=out/case;plan=read(root/'plan.json');run=read(root/'run.json')
  need(not plan.get('prepared_only') and plan.get('session')==r['session'] and plan['marker'].startswith('codex-live-'+r['session']+'-'+case+'-'),'STALE_OR_PREPARED_EVIDENCE','Fresh unprepared session-bound evidence required')
  need(run.get('passed') and run['marker']==plan['marker'] and step['started_at']<=run['started_at']<run['ended_at']<=step['ended_at'],'STALE_OR_PREPARED_EVIDENCE','Run did not originate in this step')
  need(plan['binary_sha256']==run['binary_sha256']==b['binary_sha256'],'LIVE_BINDING_CHANGED','Case used another binary')
  captures=[read(p) for p in (root/'case').glob('image-response-*.metadata.json')] if case=='native-imagegen' else [json.loads(v) for v in (root/'capture/http-index.jsonl').read_text().splitlines()]
  need(captures and all(step['started_at']<=v['request_timestamp']<v['response_timestamp']<=step['ended_at'] for v in captures),'STALE_HTTP_EVIDENCE','HTTP captures must originate in this real step')
  try:result=m.verify_native(root,b['binary_sha256']) if case=='native-imagegen' else m.verify_media(root,b['binary_sha256'])
  except (AssertionError,KeyError,ValueError,OSError,subprocess.SubprocessError) as ex:raise Failure('LIVE_COMPARISON_FAILED','Raw HTTP/wire/event/history/restart comparison failed',case=case,error=str(ex))
  need(result['case']==case,'WRONG_LIVE_ROUTE','Evidence route differs from requested case');results.append(result)
 need(len({v['tool_item_id'] for v in results})==5 and len({v['service_job_id'] for v in results if v.get('service_job_id')})==2,'LIVE_INCOMPLETE','Five distinct items and two distinct original video jobs required')
 return r,results
def live(build_dir,out,credential_file,upstream_proxy=None,confdir=None,harness_model='gpt-6.1-sol',proxy_port=18891,login_home=None):
 build_dir,b,a=validate_build(build_dir);credential=Path(credential_file).resolve()
 need(credential.is_file() and not credential.is_relative_to(Path(out).resolve()),'CREDENTIAL_REQUIRED','Existing private credential file outside evidence required; no request sent')
 out=fresh(out);(out/'logs').mkdir();env=os.environ.copy();env.pop('PYTHONOPTIMIZE',None);session=uuid.uuid4().hex;env['CODEX_USAGE_MAINT_SESSION']=session
 login_home=Path(login_home or Path.home()/'.codex').expanduser().resolve()
 need((login_home/'auth.json').is_file() and not login_home.is_relative_to(out),'CURRENT_LOGIN_REQUIRED','Existing login credentials outside evidence are required; histories and executables are never reused')
 record={'state':'live_in_progress','session':session,'build_binding':canonical(b),'required_cases':CASES,'steps':[],'driver_sha256':digest(ROOT/'runtime/live_entry.py'),'evidence_verifier_sha256':digest(ROOT/'runtime/evidence_lib.py'),'environment':{'system':platform.system(),'machine':platform.machine(),'macOS':platform.mac_ver()[0]},'no_response_replay':True}
 write(out/'live.json',record)
 try:
  for case in CASES:
   argv=[sys.executable,'-B',str(ROOT/'runtime/live_entry.py'),'--case',case,'--output',str(out/case),'--codex-bin',str(build_dir/'bin/codex'),'--harness-model',harness_model,'--proxy-port',str(proxy_port),'--codex-home',str(login_home)]
   if case!='native-imagegen':argv+=['--credential-file',str(credential)]
   if case.startswith('video'):
    image='image-dynamic' if case=='video-mcp' else 'image-mcp';argv+=['--first-frame',str(out/image/'case/provider/generated.png')]
   if upstream_proxy:argv+=['--upstream-proxy',upstream_proxy]
   if confdir:argv+=['--mitmproxy-confdir',str(Path(confdir).resolve())]
   start=time.time();print('LIVE '+case,flush=True)
   with (out/'logs'/ (case+'.log')).open('wb') as log:proc=subprocess.run(argv,env=env,stdout=log,stderr=subprocess.STDOUT)
   record['steps'].append({'case':case,'started_at':start,'ended_at':time.time(),'returncode':proc.returncode});write(out/'live.json',record)
   need(proc.returncode==0,'LIVE_STEP_FAILED','Real step failed; preserve original job, no retry or later generation attempted',case=case)
  record.update(state='live_verified',evidence_files=files_receipt(out));write(out/'live.json',record);_,results=validate_live(build_dir,out);record['results']=results;write(out/'live.json',record)
 except Exception as ex:
  record.update(state='live_failed_not_verified',failure={'code':getattr(ex,'code','VALIDATION_ERROR'),'message':str(ex)});write(out/'live.json',record);raise
 return status(build_dir,out)
def seal_production(build_dir,evidence_dir):
 out,b,a=validate_build(build_dir);evidence=Path(evidence_dir).resolve()
 need(evidence.is_dir() and not evidence.is_relative_to(ROOT),'INVALID_EVIDENCE_ROOT','Seal evidence outside the immutable maintenance bundle')
 receipt=evidence/'production.json';need(not receipt.exists(),'EVIDENCE_ALREADY_SEALED','Never overwrite a sealed production receipt')
 record={'format':'production.v1','created_at':now(),'binary_sha256':b['binary_sha256'],'patch_sha256':b['patch_sha256'],'files':{str(p.relative_to(evidence)):digest(p) for p in sorted(evidence.rglob('*')) if p.is_file()}}
 write(receipt,record)
 try:result=production_gate.verify(evidence,b,read(out/'check/source-files.json'))
 except BaseException:
  receipt.unlink();transaction.sync(evidence);raise
 return result
def status(build_dir=None,live_dir=None,production_dir=None):
 if build_dir is None:
  need(live_dir is None and production_dir is None,'BUILD_REQUIRED','A live receipt must be bound to an exact build; supply --build')
  return detect()
 out,b,a=validate_build(build_dir)
 if live_dir is None:return {'state':'built_not_live_verified','version':b['version'],'binary_sha256':b['binary_sha256'],'full_live_verified':False,'production_verified':False}
 r,results=validate_live(out,live_dir)
 production=False
 if production_dir is not None:
  try:production=production_gate.verify(production_dir,b,read(out/'check/source-files.json'))['passed']
  except (OSError,ValueError,KeyError,TypeError,AssertionError) as ex:raise Failure('PRODUCTION_EVIDENCE_FAILED',str(ex))
 return {'state':'live_verified_exact_artifacts','version':b['version'],'binary_sha256':b['binary_sha256'],'helper_sha256':b['helper_sha256'],'recorded_environment':r['environment'],'results':results,'full_live_verified':True,'production_verified':production}
def _latest_status():
 p,a=load_adapter(registry_paths()[0]);root=registry_root();need((root/'record.json').is_file(),'NO_QUALIFIED_BUILD','No qualified build exists in external state; build and qualify this exact source before installation');record=read(root/'record.json');release=root/'release'
 manifest=verify_inventory(release)
 need(manifest['patch_sha256']==a['assets']['patch']['sha256'] and manifest['source_archive_sha256']==a['assets']['source']['sha256'],'RELEASE_METADATA_MISMATCH','Release provenance differs from the exact current adapter')
 need(record['release_id']==a['release_id']==manifest['release_id'] and manifest['upstream_version']==a['version'] and manifest['upstream_commit']==a['base_commit'] and manifest['history_contract']==read(ROOT/'CURRENT.json')['history_contract'] and 'profile_id' not in manifest,'RELEASE_IDENTITY_CHANGED','Only the current release and its own history profile are supported')
 need(digest(release/'release-manifest.json')==record['release_manifest_sha256'],'RELEASE_HASH_CHANGED','Latest release manifest changed')
 need(digest(release/'bin/macos-arm64/codex')==record['binary_sha256'] and digest(release/'bin/macos-arm64/codex-code-mode-host')==record['helper_sha256'],'RELEASE_HASH_CHANGED','Latest binary/helper changed')
 need(record['state']=='live_verified_exact_artifacts','UNVERIFIED_REGISTRY_ENTRY','Only the complete current qualification is supported')
 validate_live(root/'build',root/'live');full=True
 need(digest(release/'sdk/usage_reporter.py')==read(root/'build/check/source-files.json')['sdk/python/src/openai_codex/usage_reporter.py'],'SDK_CHANGED','Shipped SDK differs from the exact checked source')
 need(record.get('production_verified') is True and tree_manifest(root/'production')==record.get('production_files'),'PRODUCTION_EVIDENCE_FAILED','Current production qualification is missing or changed')
 try:production_gate.verify(root/'production',read(root/'build/build.json'),read(root/'build/check/source-files.json'))
 except (OSError,ValueError,KeyError,TypeError,AssertionError) as ex:raise Failure('PRODUCTION_EVIDENCE_FAILED',str(ex))
 return {'state':record['state'],'policy':'latest_only','release_id':a['release_id'],'version':a['version'],'base_commit':a['base_commit'],'binary_sha256':record['binary_sha256'],'helper_sha256':record['helper_sha256'],'text_marker':a['text_marker'],'mcp_structured_key':a['mcp_structured_key'],'full_live_verified':full,'production_verified':True,'supported_other_releases':[]}
def latest_status():
 root=registry_root()
 need(root.parent.is_dir(),'NO_QUALIFIED_BUILD','No qualified build exists in external state; build and qualify this exact source before installation')
 with transaction.locked(root.parent):return _latest_status()
def versions():
 _,a=load_adapter(registry_paths()[0]);return {'project':'codex-harness-patch','release_tag':a['release_id'],'version':a['version'],'base_commit':a['base_commit'],'source_modes':['bundled','git'],'distribution':'source_only','binary_qualification_included':False,'supported_other_releases':[]}
def detect(binary=None,repo=None,ref='HEAD'):
 current=latest_status();result=dict(current)
 if binary is None and repo is None:binary=shutil.which('codex') or DEFAULT_ROOT/'codex'
 if binary:
  entry=Path(binary).resolve();target=entry;profile=None
  # The installed default launcher is a release selector, not the native binary.
  deployment_lock=transaction.locked(entry.parent) if (entry.parent/'current/release-manifest.json').is_file() or transaction._paths(entry.parent)[2].exists() else nullcontext()
  with deployment_lock:
   if (entry.parent/'current/release-manifest.json').is_file():
    release=(entry.parent/'current').resolve();manifest=read(release/'release-manifest.json')
    need(manifest['release_id']==current['release_id'] and digest(entry)==digest(registry_root()/'release/launch_release.py'),'UNSUPPORTED_BINARY','Default launcher is not the latest supported deployment')
    need(digest(release/'release-manifest.json')==digest(registry_root()/'release/release-manifest.json'),'UNSUPPORTED_DEPLOYMENT','Installed release manifest differs from the sole current package')
    profile=entry.parent/'profiles'/current['release_id']
    need(profile.is_dir() and not profile.is_symlink() and profile.resolve()==profile.absolute() and (profile/'usage-release-profile.json').is_file() and read(profile/'usage-release-profile.json')=={'release_id':current['release_id'],'history_contract':manifest['history_contract']},'UNSUPPORTED_PROFILE','Current release requires its own matching history profile')
    target=release/'bin/macos-arm64/codex'
  need(target.is_file() and digest(target)==current['binary_sha256'],'UNSUPPORTED_BINARY','Only the current exact binary is supported; version labels do not grant compatibility')
  need(digest(target.with_name('codex-code-mode-host'))==current['helper_sha256'],'UNSUPPORTED_HELPER','Only the current exact helper is supported')
  need(os.access(target,os.X_OK) and os.access(target.with_name('codex-code-mode-host'),os.X_OK),'RELEASE_NOT_EXECUTABLE','CLI and matching helper must both be executable')
  if profile is not None:verify_inventory(release)
  need(version_of(entry)[0]==current['version'],'BINARY_VERSION_MISMATCH','Actual entry version differs from current record');result.update(binary=str(target),entry=str(entry),requested_entry=str(Path(binary).absolute()),profile=str(profile) if profile else None)
 if repo:need(git_commit(repo,ref)==current['base_commit'],'UNREGISTERED_COMMIT','Only current source commit is supported');result['source_basis']='exact current Git object; working-tree edits ignored'
 return result
def install(root=None,build_dir=None):
 current=latest_status();root=Path(root or DEFAULT_ROOT).expanduser().resolve()
 need(not root.is_relative_to(ROOT.resolve()),'INVALID_INSTALL_ROOT','Install outside the maintenance bundle')
 if build_dir is not None:
  _,b,_=validate_build(build_dir)
  need(b['binary_sha256']==current['binary_sha256'] and b['helper_sha256']==current['helper_sha256'],'BUILD_NOT_CURRENT','A different rebuild must pass the full fresh live matrix and explicit promotion before installation')
 package=registry_root()/'release'
 existing=root/'releases'/current['release_id']
 if existing.exists():
  try:
   verify_inventory(existing)
   need(digest(existing/'release-manifest.json')==digest(package/'release-manifest.json'),'RELEASE_HASH_CHANGED','Conflicting current release identity')
  except (Failure,OSError,ValueError,KeyError) as ex:raise Failure('INSTALL_FAILED','Existing current installation is invalid; no files or selector changed',reason=getattr(ex,'code',type(ex).__name__))
 # The bundled installer verifies the complete inventory before changing current.
 argv=[sys.executable,'-B',str(package/'install_release.py'),'--root',str(root),'--package',str(package),'--activate',current['release_id']]
 r=command(argv);need(r.returncode==0,'INSTALL_FAILED','Current package installation failed',stderr=r.stderr[-2000:])
 entry=root/'codex';detected=detect(entry)
 need(detected['release_id']==current['release_id'],'INSTALL_FAILED','Installed selector does not select current')
 return {'state':'installed_current','root':str(root),'release_id':current['release_id'],'binary_sha256':current['binary_sha256'],'detected':detected}
def smoke(out,binary=None):
 detected=detect(binary);need(detected.get('profile'),'DEPLOYMENT_REQUIRED','Smoke requires a current installed selector and its own profile')
 argv=[sys.executable,'-B',str(ROOT/'runtime/smoke.py'),'--binary',detected['requested_entry'],'--home',detected['profile'],'--sdk',str(Path(detected['binary']).parents[2]/'sdk/usage_reporter.py'),'--expected-sha',detected['binary_sha256'],'--out',str(Path(out).resolve())]
 r=command(argv);need(r.returncode==0,'SMOKE_FAILED','Current local usage acceptance failed',stderr=r.stderr[-3000:])
 result=read(Path(out)/'result.json');need(result['passed'] and result['actual_binary_sha256']==detected['binary_sha256'],'SMOKE_FAILED','Smoke used another executable');return result
def refresh_release_manifest(release,release_id):
 path=Path(release)/'release-manifest.json';previous=read(path);manifest=copy.deepcopy(previous)
 try:identity=release_provenance.expected(release)
 except (OSError,ValueError,KeyError,TypeError) as ex:raise Failure('RELEASE_METADATA_MISMATCH',str(ex))
 need(identity['release_id']==release_id,'RELEASE_METADATA_MISMATCH','Release identity differs from checked build metadata')
 manifest.update(identity)
 manifest['files']=[{'path':str(p.relative_to(release)),'sha256':digest(p),'bytes':p.stat().st_size} for p in sorted(Path(release).rglob('*')) if p.is_file() and p.name!='release-manifest.json']
 # A qualification-only promotion must preserve the deployed package bytes,
 # including its original JSON formatting. Changed artifacts still rehash.
 if manifest!=previous:write(path,manifest)
 return digest(path)
def assemble_release(build_dir,live_dir,out):
 build_dir,b,a=validate_build(build_dir);validate_live(build_dir,live_dir)
 release=Path(out).resolve();need(not release.is_relative_to(ROOT.resolve()),'OUTPUT_IN_SOURCE_PROJECT','Release packages must stay outside the source project');need(not release.exists(),'OUTPUT_EXISTS','Release assembly requires a new directory')
 shutil.copytree(ROOT/'templates',release);(release/'bin/macos-arm64').mkdir(parents=True);(release/'sdk').mkdir()
 release_id=a['release_id']
 for f in release.rglob('*'):
  if f.is_file():f.chmod(0o644)
 for name in ['codex','codex-code-mode-host']:shutil.copyfile(build_dir/'bin'/name,release/'bin/macos-arm64'/name);(release/'bin/macos-arm64'/name).chmod(0o755)
 # All shipped runtime bytes come from the exact checked build inputs.
 reporter=build_dir/'check/source/sdk/python/src/openai_codex/usage_reporter.py'
 source_files=read(build_dir/'check/source-files.json')
 need(digest(reporter)==source_files['sdk/python/src/openai_codex/usage_reporter.py'],'SOURCE_CHANGED','Usage SDK differs from the checked build')
 shutil.copyfile(reporter,release/'sdk/usage_reporter.py')
 shutil.copyfile(ROOT/'release_provenance.py',release/'release_provenance.py')
 shutil.copyfile(ROOT/'templates/install_release.py',release/'install_release.py')
 shutil.copyfile(ROOT/'transaction.py',release/'transaction.py')
 shutil.copyfile(build_dir/'check/adapter/usage.patch',release/'codex-0.172.0.patch')
 manifest={'base_version':a['version'],'base_commit':a['base_commit'],'source_archive_sha256':a['assets']['source']['sha256'],'platform':'macos-arm64','text_marker':a['text_marker'],'mcp_structured_key':a['mcp_structured_key']};manifest.update(release_id=release_id,patch_sha256=a['assets']['patch']['sha256'],signed_binary_sha256={'codex':b['binary_sha256'],'codex-code-mode-host':b['helper_sha256']})
 for key in ['post_build_source_changes','full_live_verified','production_verified','qualification']:manifest.pop(key,None)
 write(release/'manifest.json',manifest)
 (release/'README.md').write_text('# Codex '+release_id+'\n\n本包绑定精确构建、补丁和五项真实调用证据。完整生产资格由维护工具当前登记项及其封存证据验证；单独组装包不授予生产资格。\n\nusage.v1 和 quantity 字符串按原值透传，工具报告与主模型上下文统计分别保留，不推算费用或预算。\n')
 write(release/'VALIDATION.json',{'release_id':release_id,'binary_sha256':b['binary_sha256'],'helper_sha256':b['helper_sha256'],'build_binding':canonical(b),'tests':b['tests'],'fresh_live':read(Path(live_dir)/'live.json')['results'],'prior_evidence_replayed':False})
 (release/'SHA256SUMS').write_text(''.join(digest(p)+'  '+str(p.relative_to(release))+'\n' for p in sorted(release.rglob('*')) if p.is_file() and p.name not in ['SHA256SUMS','release-manifest.json']))
 write(release/'release-manifest.json',{'release_id':release_id,'history_contract':read(ROOT/'CURRENT.json')['history_contract']})
 refresh_release_manifest(release,release_id)
 return {'release_id':release_id,'package':str(release),'manifest_sha256':digest(release/'release-manifest.json')}
def qualified_tool_metadata(tool,current,production):
 need(production.get('passed') is True,'PRODUCTION_EVIDENCE_FAILED','Complete production verification is required before qualification metadata changes')
 result=copy.deepcopy(tool)
 result.update(current=copy.deepcopy(current),full_live_verified_for_current_binary=True,production_qualified=True,qualification_scope='Exact current build passed fresh five-case live and complete production verification')
 return result
def promote(build_dir,live_dir,out=None,production_dir=None):
 build_dir,b,a=validate_build(build_dir);validate_live(build_dir,live_dir)
 need(production_dir is not None,'PRODUCTION_EVIDENCE_REQUIRED','Complete fresh production evidence is required before publication')
 try:production=production_gate.verify(production_dir,b,read(build_dir/'check/source-files.json'))
 except (OSError,ValueError,KeyError,TypeError,AssertionError) as ex:raise Failure('PRODUCTION_EVIDENCE_FAILED',str(ex))
 destination=registry_root()
 need(out is None or Path(out).resolve()==destination,'LATEST_ONLY','Promotion must target the single external latest registry')
 destination.parent.mkdir(parents=True,exist_ok=True)
 with transaction.locked(destination.parent):
  with __import__('tempfile').TemporaryDirectory(prefix='.'+destination.parent.name+'-work-',dir=destination.parent.parent) as temporary:
   stage=Path(temporary)/'latest';stage.mkdir()
   # Existing IDs are immutable. Qualification may not replace different bytes.
   if destination.exists():
    record=read(destination/'record.json')
    need(record['binary_sha256']==b['binary_sha256'] and record['helper_sha256']==b['helper_sha256'],'RELEASE_HASH_CHANGED','Release tag already names a different build; choose a new release tag before publication')
   shutil.copytree(build_dir,stage/'build',ignore=shutil.ignore_patterns('target','.git','node_modules','__pycache__'));shutil.copytree(live_dir,stage/'live');shutil.copytree(production_dir,stage/'production')
   release=stage/'release';assemble_release(build_dir,live_dir,release)
   write(stage/'record.json',{'production_verified':True,'production_files':tree_manifest(stage/'production'),'format':3,'release_id':a['release_id'],'state':'live_verified_exact_artifacts','binary_sha256':b['binary_sha256'],'helper_sha256':b['helper_sha256'],'release_manifest_sha256':digest(release/'release-manifest.json'),'fresh_five_case_live_verified':True})
   if destination.exists():need(digest(destination/'release/release-manifest.json')==digest(release/'release-manifest.json'),'RELEASE_HASH_CHANGED','Existing release files are immutable')
   transaction.publish(destination.parent,[('latest',stage)])
 return {'state':'promoted_exact_latest_artifacts','latest':latest_status(),'source_repository_modified':False}
