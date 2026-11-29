"""Keep credentials, generated binaries and runtime evidence out of source Git."""
from pathlib import Path
import hashlib,re,tarfile

SECRET=re.compile(rb'sk-or-v1-[0-9a-f]{64}\b|gh[pousr]_[A-Za-z0-9]{36,255}\b')
FIXED={'README.md','LICENSE','NOTICE','.gitignore','CURRENT.json','TOOL.json','adapter.json','PINNED.json','source/source.tar.gz','patches/codex-0.172.0.patch'}
SOURCE_DIRS={'runtime','tests','sdk','templates','scripts'}

def verify(root):
 root=Path(root)
 for p in root.rglob('*'):
  rel=p.relative_to(root)
  if '.git' in rel.parts:continue
  if p.is_symlink():raise ValueError('Source project symlinks are not permitted: '+str(rel))
  if not p.is_file():continue
  name=str(rel)
  allowed=(name in FIXED or (len(rel.parts)==1 and p.suffix=='.py') or
           (len(rel.parts)==2 and rel.parts[0] in SOURCE_DIRS and p.suffix=='.py') or
           (rel.parts[:2]==('.github','workflows') and len(rel.parts)==3 and p.suffix in ('.yml','.yaml')))
  if not allowed:raise ValueError('Generated, binary or unsupported repository file: '+name)
  if p.suffix=='.py':
   try:compile(p.read_bytes(),str(p),'exec')
   except (SyntaxError,ValueError):raise ValueError('Invalid Python source or disguised binary: '+name) from None
  if SECRET.search(p.read_bytes()):raise ValueError('Credential-shaped content found: '+name)
 # The only binary container allowed in Git is the exact upstream source
 # archive. Inspect its contents as well; artifacts/evidence are never bundled.
 # These eight exact public upstream test files intentionally contain fake
 # credential strings used by credential-redaction tests. Hash-bind those
 # fixtures; edited files and any credential in newly authored code still fail.
 fixtures={
  'codex-rs/core/src/shell_snapshot_sandbox_tests.rs':'f5e39b52ddef374d073dd9f1a3bdcdefb389cf59baa2f3837068da879a9656a5',
  'codex-rs/core/src/shell_snapshot_tests.rs':'fd0859a1fc7a580376305464b3681ac0b373358cf9443f6480b817e2afcec8fd',
  'codex-rs/core/src/tools/runtimes/mod_tests.rs':'5e1faf0dbc49c635cf35af550f5f792a67d3966deb93e10797ace902199ef7a3',
  'codex-rs/core/tests/suite/approvals.rs':'725ca5ab7ab8822dec8ecb4d429844139e97fe18f69427a8ce0bfd4fab0b4109',
  'codex-rs/network-proxy/src/credential_broker/configured_tests.rs':'c16a1ae79eb26a385489818e10208335b37a533686664d8c177a08c1d1321ee4',
  'codex-rs/network-proxy/src/credential_broker_tests.rs':'c51de28ab580feca59fd396b4aeaed5f9ce96f21bd8a475089324b2dac41914a',
  'codex-rs/network-proxy/src/remote_config_tests.rs':'19e315f7818d97a1f00d2e2e3d9eac7b968b8124084e285e09f2455b568df9d3',
  'codex-rs/shell-command/src/shell_snapshot_tests.rs':'0c83e2d66d575be57b0d0922238fe5f9b4c71bcc0625a7ab1667e8d8475e8821',
 }
 with tarfile.open(root/'source/source.tar.gz') as archive:
  for member in archive:
   if member.isfile():
    digest=hashlib.sha256();flagged=False
    with archive.extractfile(member) as stream:
     tail=b''
     while block:=stream.read(1048576):
      digest.update(block);flagged |= bool(SECRET.search(tail+block));tail=block[-512:]
    if flagged and fixtures.get(member.name)!=digest.hexdigest():raise ValueError('Credential-shaped content found in upstream source archive')
 return True
