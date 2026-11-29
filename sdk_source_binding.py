"""Freeze the actual TypeScript/MCP test sources separately from dependencies."""
from pathlib import Path
import hashlib,json,shutil,os

def digest(path):
 with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def selected(files):
 return {p:h for p,h in files.items() if p.startswith(('sdk/typescript/','scripts/mcp_conformance/')) or p in ('package.json','pnpm-lock.yaml','pnpm-workspace.yaml')}

def verify(source,expected):
 source=Path(source)
 # The upstream SDK resolver prefers this legacy layout over scripts/.
 # It is absent from this pinned source, so any node here is an unbound shadow.
 if os.path.lexists(source/'public/scripts/mcp_conformance'):raise ValueError('Unbound public MCP conformance shadow directory')
 for rel,h in expected.items():
  if digest(source/rel)!=h:raise ValueError('SDK qualification source changed: '+rel)
 actual={str(p.relative_to(source)) for p in (source/'sdk/typescript/tests').rglob('*.test.ts')}
 if actual!={p for p in expected if p.startswith('sdk/typescript/tests/') and p.endswith('.test.ts')}:raise ValueError('SDK test file catalog changed')

def freeze(source,build,snapshot):
 expected=selected(json.loads((Path(build)/'check/source-files.json').read_text()))
 if not expected:raise ValueError('SDK source inventory missing')
 verify(source,expected);snapshot=Path(snapshot);snapshot.mkdir(exist_ok=False)
 for rel in expected:
  dest=snapshot/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(Path(source)/rel,dest)
 return expected
