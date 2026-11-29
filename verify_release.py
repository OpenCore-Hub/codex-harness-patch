#!/usr/bin/env python3
"""Verify a source-only patch release; never import old binary qualification."""
import sys,json
from pathlib import Path
sys.dont_write_bytecode=True
if sys.version_info<(3,12) or sys.flags.optimize:raise SystemExit('Normal Python 3.12+ is required')
import engine as e
import repository_policy
try:
 with e.transaction.locked(e.ROOT):
  repository_policy.verify(e.ROOT)
  e.pins();_,a=e.load_adapter(e.ROOT/'adapter.json')
  expected=set(e.read(e.ROOT/'PINNED.json')['files'])|{'PINNED.json'}
  actual={str(p.relative_to(e.ROOT)) for p in e.ROOT.rglob('*') if p.is_file() and '.git' not in p.relative_to(e.ROOT).parts}
  e.need(actual==expected,'SOURCE_FILE_SET_CHANGED','Unexpected or missing source files',difference=sorted(actual^expected))
  print(json.dumps({'passed':True,'release_tag':a['release_id'],'source_only':True,'binary_qualification_included':False,'inputs_verified':len(expected),'model_network_calls':0},indent=2))
except Exception as ex:
 print(json.dumps({'passed':False,'code':getattr(ex,'code','SOURCE_VERIFICATION_FAILED'),'message':str(ex)},indent=2));raise SystemExit(2)
