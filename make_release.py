#!/usr/bin/env python3
"""Explicitly refresh source-input pins after a reviewed source change."""
from pathlib import Path
import hashlib,json,sys
sys.dont_write_bytecode=True
import transaction
ROOT=Path(__file__).resolve().parent

def source_paths(root):
    return sorted(p for p in root.rglob('*') if p.is_file() and '.git' not in p.relative_to(root).parts and p.name!='PINNED.json')

def main():
    with transaction.locked(ROOT):
        files={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source_paths(ROOT)}
        transaction.atomic_bytes(ROOT/'PINNED.json',(json.dumps({'format':3,'release_tag':json.loads((ROOT/'TOOL.json').read_text())['release_tag'],'distribution':'source_only','files':files},indent=2)+'\n').encode())
    print(json.dumps({'source_inputs_pinned':len(files),'distribution':'source_only'}))
if __name__=='__main__':main()
