"""Reproduce pinned upstream setup-rusty-v8 without shipping binary dependencies.

Trust chain: pinned Codex source -> manifest digest -> exactly two assets.
Artifacts are cached outside the Git project; no old Codex/helper is used.
"""
from pathlib import Path
import hashlib,os,stat,tempfile,tomllib,urllib.request,urllib.error
import transaction

class DependencyError(Exception):
 def __init__(self,code,message):self.code=code;super().__init__(message)

def sha(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def checksums(data):
 rows={}
 for line in data.decode('ascii').splitlines():
  fields=line.split()
  if len(fields)!=2 or len(fields[0])!=64 or any(c not in '0123456789abcdef' for c in fields[0]):raise DependencyError('DEPENDENCY_MANIFEST_INVALID','Malformed upstream dependency checksum manifest')
  name=fields[1].removeprefix('*')
  if name in rows or Path(name).name!=name:raise DependencyError('DEPENDENCY_MANIFEST_INVALID','Duplicate or unsafe upstream dependency path')
  rows[name]=fields[0]
 return rows

def download(url,path,expected,limit):
 path=Path(path)
 if path.is_symlink():raise DependencyError('DEPENDENCY_CACHE_INVALID','Dependency cache file must not be a symlink')
 if path.exists():
  if not path.is_file() or sha(path)!=expected:raise DependencyError('DEPENDENCY_HASH_MISMATCH','Cached dependency does not match pinned upstream SHA256: '+path.name)
  return
 temporary=None
 try:
  request=urllib.request.Request(url,headers={'User-Agent':'codex-harness-patch'})
  with urllib.request.urlopen(request,timeout=60) as response,tempfile.NamedTemporaryFile(dir=path.parent,prefix='.dependency-download-',delete=False) as output:
   temporary=Path(output.name);digest=hashlib.sha256();size=0
   if not response.url.startswith('https://'):raise DependencyError('DEPENDENCY_DOWNLOAD_FAILED','Dependency redirect must use HTTPS')
   while block:=response.read(1048576):
    size+=len(block)
    if size>limit:raise DependencyError('DEPENDENCY_TOO_LARGE','Upstream dependency exceeds its physical size bound')
    output.write(block);digest.update(block)
   output.flush();os.fsync(output.fileno())
  if digest.hexdigest()!=expected:raise DependencyError('DEPENDENCY_HASH_MISMATCH','Downloaded dependency does not match pinned upstream SHA256: '+path.name)
  os.replace(temporary,path);transaction.sync(path.parent)
 except (OSError,urllib.error.URLError,TimeoutError):
  raise DependencyError('DEPENDENCY_DOWNLOAD_FAILED','Cannot download pinned upstream V8 dependency; no fallback executable will be used') from None
 finally:
  if temporary is not None:temporary.unlink(missing_ok=True)

def prepare(source,project,offline=False):
 source=Path(source);project=Path(project).resolve()
 lock=tomllib.loads((source/'codex-rs/Cargo.lock').read_text())
 packages=[p for p in lock['package'] if p['name']=='v8']
 if len(packages)!=1:raise DependencyError('DEPENDENCY_SOURCE_INVALID','Expected exactly one pinned v8 crate')
 version=packages[0]['version'];target='aarch64-apple-darwin';profile='ptrcomp_sandbox_release'
 if any(c not in '0123456789.' for c in version):raise DependencyError('DEPENDENCY_SOURCE_INVALID','Invalid pinned v8 version')
 manifest='rusty_v8_'+profile+'_'+target+'.sha256'
 archive='librusty_v8_'+profile+'_'+target+'.a.gz';binding='src_binding_'+profile+'_'+target+'.rs'
 trusted=checksums((source/'third_party/v8'/('rusty_v8_'+version.replace('.','_')+'_release_manifests.sha256')).read_bytes())
 if manifest not in trusted:raise DependencyError('DEPENDENCY_SOURCE_INVALID','Pinned upstream V8 release manifest is missing')
 raw=Path(os.environ.get('CODEX_HARNESS_DEPENDENCY_CACHE',str(Path.home()/'.cache/codex-harness-patch/dependencies'))).expanduser()
 if raw.is_symlink():raise DependencyError('DEPENDENCY_CACHE_INVALID','Dependency cache must not be a symlink')
 cache=(raw/('v8-'+version+'-'+target)).resolve()
 if cache.is_relative_to(project):raise DependencyError('OUTPUT_IN_SOURCE_PROJECT','Dependency binaries must remain outside the source project')
 cache.parent.mkdir(parents=True,exist_ok=True)
 with transaction.locked(cache):
  if cache.is_symlink():raise DependencyError('DEPENDENCY_CACHE_INVALID','Dependency cache must not be a symlink')
  cache.mkdir(exist_ok=True)
  for abandoned in cache.glob('.dependency-download-*'):
   info=abandoned.lstat()
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():raise DependencyError('DEPENDENCY_CACHE_INVALID','Unexpected abandoned dependency download')
   abandoned.unlink()
  base='https://github.com/openai/codex/releases/download/rusty-v8-v'+version+'/'
  def obtain(name,expected,limit):
   path=cache/name
   if offline and not path.exists():raise DependencyError('DEPENDENCY_MISSING_OFFLINE','Pinned V8 dependency is not cached; run once without --offline: '+name)
   download(base+name,path,expected,limit)
  obtain(manifest,trusted[manifest],16384)
  rows=checksums((cache/manifest).read_bytes())
  if set(rows)!={archive,binding}:raise DependencyError('DEPENDENCY_MANIFEST_INVALID','Expected exactly the upstream V8 archive and binding')
  obtain(archive,rows[archive],512*1024*1024);obtain(binding,rows[binding],16*1024*1024)
 return {'RUSTY_V8_ARCHIVE':str(cache/archive),'RUSTY_V8_SRC_BINDING_PATH':str(cache/binding),'RUSTY_V8_ARCHIVE_SHA256':rows[archive]}, {'kind':'upstream-v8','version':version,'target':target,'release_url':base,'manifest_sha256':trusted[manifest],'assets':rows,'cache':str(cache),'offline':offline}
