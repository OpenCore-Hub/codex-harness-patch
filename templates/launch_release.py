#!/usr/bin/env python3
"""Launch the sole active release using its own history profile."""
from pathlib import Path
import json,os,sys
root=Path(__file__).resolve().parent
package=(root/'current').resolve(strict=True)
if package.parent!=root/'releases':raise SystemExit('Invalid active release')
manifest=json.loads((package/'release-manifest.json').read_text())
if package.name!=manifest['release_id']:raise SystemExit('Invalid release identity')
home=root/'profiles'/package.name
if home.is_symlink() or home.resolve()!=home.absolute():raise SystemExit('History profile aliases are not accepted')
identity=json.loads((home/'usage-release-profile.json').read_text())
if identity!={'release_id':package.name,'history_contract':manifest['history_contract']}:raise SystemExit('Incompatible history profile')
env=os.environ.copy();env['CODEX_HOME']=str(home)
binary=package/'bin/macos-arm64/codex'
os.execve(binary,[str(binary),*sys.argv[1:]],env)
