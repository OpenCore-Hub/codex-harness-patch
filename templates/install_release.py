"""Local release activation with verified files and separate protocol histories.

This is an internal macOS arm64 distribution. Never points an older binary at a
new protocol's history. Activation is an atomic symlink change, with fsync.
"""
from pathlib import Path
import argparse,hashlib,json,os,re,shutil,sys,uuid,tempfile
sys.dont_write_bytecode=True
import transaction
import release_provenance

def digest(path):
 value=hashlib.sha256()
 with path.open('rb') as source:
  for block in iter(lambda:source.read(1024*1024),b''):value.update(block)
 return value.hexdigest()

def verify(package):
 manifest=json.loads((package/'release-manifest.json').read_text())
 if manifest['release_id'] in ('.','..') or not re.fullmatch(r'[A-Za-z0-9._-]+',manifest['release_id']):raise RuntimeError('Invalid release id')
 inventory={str(v.relative_to(package)) for v in package.rglob('*') if v.is_file()}-{'release-manifest.json'}
 if any(v.is_symlink() for v in package.rglob('*')):raise RuntimeError('Release symlinks are not accepted')
 declared=[v['path'] for v in manifest['files']]
 if len(declared)!=len(set(declared)) or inventory!=set(declared):raise RuntimeError('Release inventory mismatch')
 for row in manifest['files']:
  path=(package/row['path']).resolve()
  if not path.is_relative_to(package.resolve()) or not path.is_file():raise RuntimeError('Invalid release path')
  if path.stat().st_size!=row['bytes'] or digest(path)!=row['sha256']:raise RuntimeError('Release hash mismatch: '+row['path'])
 release_provenance.verify(package,manifest)
 for name in ['codex','codex-code-mode-host']:
  path=package/'bin/macos-arm64'/name
  if not path.is_file() or not os.access(path,os.X_OK):raise RuntimeError('Release binary is not executable: '+name)
 return manifest

def sync_dir(path):
 descriptor=os.open(path,os.O_RDONLY)
 try:os.fsync(descriptor)
 finally:os.close(descriptor)

def private_layout(root,name):
 path=root/name
 if path.is_symlink():raise RuntimeError('Deployment directory aliases are not accepted')
 path.mkdir(parents=True,exist_ok=True)
 if path.resolve()!=path.absolute():raise RuntimeError('Deployment directory aliases are not accepted')
 return path

def clean_stages(releases):
 for path in releases.glob('.stage-*'):
  if not re.fullmatch(r'\.stage-[0-9a-f]{32}',path.name):continue
  if path.is_symlink() or not path.is_dir() or path.stat().st_uid!=os.getuid():raise RuntimeError('Unexpected abandoned installation stage')
  path.chmod(0o700)
  for child in path.rglob('*'):
   if child.is_symlink():raise RuntimeError('Symlink in abandoned installation stage')
   if child.is_dir():child.chmod(0o700)
  shutil.rmtree(path);sync_dir(releases)

def activate(root,release,profile_source=None):
 root=Path(root).resolve()
 if release in ('.','..') or not re.fullmatch(r'[A-Za-z0-9._-]+',release):raise ValueError('Invalid release id')
 package=root/'releases'/release
 if verify(package)['release_id']!=release:raise RuntimeError('Release directory identity mismatch')
 profiles=private_layout(root,'profiles');home=profiles/release
 if home.is_symlink():raise RuntimeError('History profile aliases are not accepted')
 home.mkdir(parents=True,exist_ok=True,mode=0o700)
 home.chmod(0o700)
 marker=home/'usage-release-profile.json'
 identity={'release_id':release,'history_contract':verify(package)['history_contract']}
 if marker.exists() and json.loads(marker.read_text())!=identity:raise RuntimeError('Profile protocol mismatch')
 sync_dir(home);sync_dir(home.parent)
 with tempfile.TemporaryDirectory(prefix='.activate-',dir=root.parent) as temporary:
  staging=Path(temporary)
  (staging/'marker').write_text(json.dumps(identity))
  (staging/'selector').symlink_to(Path('releases')/release,target_is_directory=True)
  shutil.copy2(package/'launch_release.py',staging/'launcher');(staging/'launcher').chmod(0o555)
  replacements=[(str(marker.relative_to(root)),staging/'marker')]
  # Profile settings and installed user Skills may be shared; protocol history
  # is always fresh. Existing profile files are never overwritten.
  profile_source=Path(profile_source or Path.home()/'.codex').expanduser().resolve()
  for name in ['auth.json','config.toml']:
   if not (home/name).exists() and (profile_source/name).is_file():
    shutil.copyfile(profile_source/name,staging/name);(staging/name).chmod(0o600)
    replacements.append((str((home/name).relative_to(root)),staging/name))
  source_skills=profile_source/'skills'
  if source_skills.is_dir():
   skills=home/'skills';skills.mkdir(exist_ok=True,mode=0o700);sync_dir(home)
   for item in sorted(source_skills.iterdir()):
    if not item.name.startswith('.') and (item/'SKILL.md').is_file() and not os.path.lexists(skills/item.name):
     link=staging/('skill-'+item.name);link.symlink_to(item.resolve(),target_is_directory=True)
     replacements.append((str((skills/item.name).relative_to(root)),link))
  replacements.extend([('codex',staging/'launcher'),('current',staging/'selector')])
  transaction.publish(root,replacements)

def install(root,package):
 root=Path(root).resolve();releases=private_layout(root,'releases');clean_stages(releases)
 manifest=verify(package);release=manifest['release_id'];target=root/'releases'/release
 if target.exists():
  verify(target)
  if digest(target/'release-manifest.json')!=digest(package/'release-manifest.json'):raise RuntimeError('Release id already exists with different content')
 else:
  target.parent.mkdir(parents=True,exist_ok=True)
  temporary=target.parent/('.stage-'+uuid.uuid4().hex)
  try:
   shutil.copytree(package,temporary);verify(temporary)
   # Executable and SDK trees are immutable; Python imports must not create
   # an unverified bytecode cache inside an installed release.
   for path in temporary.rglob('*'):
    if path.is_file():path.chmod(0o555 if os.access(path,os.X_OK) else 0o444)
   for path in temporary.rglob('*'):
    if path.is_file():
     with path.open('rb') as source:os.fsync(source.fileno())
   for directory in sorted((v for v in temporary.rglob('*') if v.is_dir()),key=lambda v:len(v.parts),reverse=True):
    directory.chmod(0o555);sync_dir(directory)
   sync_dir(temporary);os.rename(temporary,target);target.chmod(0o555);sync_dir(target);sync_dir(target.parent)
  finally:
   if temporary.exists():
    temporary.chmod(0o755)
    for path in temporary.rglob('*'):
     if path.is_dir():path.chmod(0o755)
    shutil.rmtree(temporary)
 return release

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True);parser.add_argument('--package',type=Path);parser.add_argument('--activate');parser.add_argument('--profile-source',type=Path);args=parser.parse_args()
 root=args.root.resolve();root.mkdir(parents=True,exist_ok=True)
 with transaction.locked(root):
  if args.package:
   release=install(root,args.package.resolve());print(release)
  if args.activate:activate(root,args.activate,args.profile_source);print('Activated '+args.activate)
if __name__=='__main__':main()
