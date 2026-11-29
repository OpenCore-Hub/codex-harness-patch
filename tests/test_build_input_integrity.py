"""Regress source provenance and Cargo output selection without paid calls."""
from pathlib import Path
import json,os,tempfile,unittest
import engine as e

class BuildInputs(unittest.TestCase):
 def test_extra_actual_inputs_and_hidden_files_are_rejected(self):
  for extra in ['src/grpc/extra.proto','src/input.inc','.cargo/extra','target/generated.rs','node_modules/input.js']:
   with self.subTest(extra=extra),tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);expected=root/'expected';actual=root/'actual';expected.mkdir();actual.mkdir()
    for directory in [expected,actual]:(directory/'Cargo.toml').write_text('original')
    manifest=e.tree_manifest(expected);path=actual/extra;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('unverified input')
    with self.assertRaises(e.Failure) as caught:e.verified_source(expected,manifest,actual)
    self.assertEqual(caught.exception.code,'EXTRA_BUILD_INPUT')
 def test_expected_source_links_are_preserved_but_new_aliases_rejected(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);expected=root/'expected';actual=root/'actual';expected.mkdir();actual.mkdir()
   for directory in [expected,actual]:
    (directory/'COPYING').write_text('license');(directory/'LICENSE').symlink_to('COPYING')
   manifest=e.tree_manifest(expected);self.assertEqual(e.verified_source(expected,manifest,actual),actual.resolve())
   (actual/'LICENSE').unlink();(actual/'LICENSE').symlink_to(expected/'COPYING')
   with self.assertRaises(e.Failure) as caught:e.verified_source(expected,manifest,actual)
   self.assertEqual(caught.exception.code,'SOURCE_CHANGED')
 def test_changed_executable_mode_is_rejected(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);expected=root/'expected';actual=root/'actual';expected.mkdir();actual.mkdir()
   for directory in [expected,actual]:(directory/'build.sh').write_text('same bytes');(directory/'build.sh').chmod(0o755)
   manifest=e.tree_manifest(expected);(actual/'build.sh').chmod(0o644)
   with self.assertRaises(e.Failure) as caught:e.verified_source(expected,manifest,actual)
   self.assertEqual(caught.exception.code,'SOURCE_CHANGED')
 def artifact(self,name,path,kind=None):
  return {'reason':'compiler-artifact','target':{'name':name,'kind':kind or ['bin']},'executable':str(path)}
 def test_cargo_report_selects_new_target_output_not_stale_default(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);target=root/'target';records=[];expected={}
   for name in ['codex','codex-code-mode-host']:
    old=target/'release'/name;old.parent.mkdir(parents=True,exist_ok=True);old.write_text('OLD')
    new=target/'aarch64-apple-darwin/release'/name;new.parent.mkdir(parents=True,exist_ok=True);new.write_text('NEW');new.chmod(0o755);expected[name]=new.resolve()
    records.append(self.artifact(name,new))
   log=root/'cargo.log';log.write_text('\n'.join(json.dumps(v) for v in records)+'\n')
   self.assertEqual(e.cargo_executables(log,target),expected)
 def test_missing_ambiguous_outside_and_nonexecutable_outputs_fail_closed(self):
  for case in ['missing','ambiguous','outside','nonexecutable']:
   with self.subTest(case=case),tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);target=root/'target';target.mkdir();records=[]
    for name in ['codex','codex-code-mode-host']:
     path=target/name;path.write_text('NEW');path.chmod(0o755);records.append(self.artifact(name,path))
    if case=='missing':records.pop()
    elif case=='ambiguous':
     other=target/'other';other.write_text('other');other.chmod(0o755);records.append(self.artifact('codex',other))
    elif case=='outside':records[0]['executable']=str(root/'outside')
    else:(target/'codex').chmod(0o644)
    log=root/'cargo.log';log.write_text('\n'.join(json.dumps(v) for v in records)+'\n')
    with self.assertRaises(e.Failure):e.cargo_executables(log,target)
