"""Crash real installer activation; synthetic packages, no model/provider calls."""
from pathlib import Path
import hashlib
import importlib.util
import json
import multiprocessing
import os
import shutil
import tempfile
import unittest
import transaction
from release_fixture import provenance

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('release_installer',ROOT/'templates/install_release.py');installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)


def package(path, release):
 path.mkdir();(path/'bin/macos-arm64').mkdir(parents=True)
 for name in ['codex','codex-code-mode-host']:
  native=path/'bin/macos-arm64'/name;native.write_text(release);native.chmod(0o755)
 (path/'launch_release.py').write_text('new-launcher')
 identity=provenance(path,release)
 files=[{'path':str(p.relative_to(path)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size} for p in path.rglob('*') if p.is_file()]
 (path/'release-manifest.json').write_text(json.dumps(identity|{'history_contract':'opaque-0172-v1','files':files}));return path


def activate_killed(root, source, phase):
 original=transaction.publish
 def crashable(root,replacements):return original(root,replacements,lambda at:os._exit(73) if at==phase else None)
 transaction.publish=crashable
 with transaction.locked(root):installer.activate(root,'0.172.0-usage-v1-r2',source)


class ActivationTransactions(unittest.TestCase):
 def test_kill_each_activation_phase_recovers_without_mixing_history(self):
  phases=['prepared','replace-0','replace-1','replace-2','backup-3','replace-3','backup-4','replace-4','committed']
  for phase in phases:
   with self.subTest(phase=phase),tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp);root=base/'deployment';root.mkdir();(root/'releases').mkdir()
    source=base/'user';source.mkdir();(source/'auth.json').write_text('{"synthetic":"private"}');(source/'config.toml').write_text('model="test"')
    old=package(root/'releases/0.172.0-usage-v1-r1','0.172.0-usage-v1-r1');(root/'current').symlink_to('releases/0.172.0-usage-v1-r1');(root/'codex').write_text('old-launcher')
    old_home=root/'profiles/0.172.0-usage-v1-r1';old_home.mkdir(parents=True);(old_home/'history.jsonl').write_text('old-history-must-stay')
    new=package(base/'new','0.172.0-usage-v1-r2');installer.install(root,new)
    p=multiprocessing.Process(target=activate_killed,args=(root,source,phase));p.start();p.join(10);self.assertEqual(p.exitcode,73)
    with transaction.locked(root):
     self.assertEqual(os.readlink(root/'current'),'releases/0.172.0-usage-v1-r2')
     self.assertEqual((root/'codex').read_text(),'new-launcher')
     home=root/'profiles/0.172.0-usage-v1-r2'
     self.assertEqual(json.loads((home/'usage-release-profile.json').read_text())['release_id'],'0.172.0-usage-v1-r2')
     self.assertEqual((home/'auth.json').read_bytes(),(source/'auth.json').read_bytes());self.assertEqual((home/'auth.json').stat().st_mode&0o777,0o600)
     self.assertFalse((home/'history.jsonl').exists());self.assertEqual((old_home/'history.jsonl').read_text(),'old-history-must-stay')
     self.assertFalse(transaction.recover(root))

 def test_install_copy_failure_leaves_selector_and_launcher_unchanged(self):
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as tmp:
   base=Path(tmp);root=base/'deployment';root.mkdir();(root/'current').symlink_to('releases/old');(root/'codex').write_text('old-launcher');new=package(base/'new','0.172.0-usage-v1-r2')
   with patch.object(installer.shutil,'copytree',side_effect=OSError(28,'injected disk full')):
    with self.assertRaises(OSError):installer.install(root,new)
   self.assertEqual(os.readlink(root/'current'),'releases/old');self.assertEqual((root/'codex').read_text(),'old-launcher')

 def test_interrupted_immutable_copy_is_cleaned_before_reinstall(self):
  with tempfile.TemporaryDirectory() as tmp:
   base=Path(tmp);root=base/'deployment';root.mkdir();new=package(base/'new','0.172.0-usage-v1-r2')
   def die_before_rename():
    original=os.rename
    def rename(source,dest,*args,**kwargs):
     if Path(source).name.startswith('.stage-'):os._exit(74)
     return original(source,dest,*args,**kwargs)
    installer.os.rename=rename
    with transaction.locked(root):installer.install(root,new)
   process=multiprocessing.get_context('fork').Process(target=die_before_rename);process.start();process.join(10);self.assertEqual(process.exitcode,74)
   self.assertEqual(len(list((root/'releases').glob('.stage-*'))),1)
   with transaction.locked(root):installer.install(root,new)
   self.assertEqual(list((root/'releases').glob('.stage-*')),[])
   self.assertEqual(installer.verify(root/'releases/0.172.0-usage-v1-r2')['release_id'],'0.172.0-usage-v1-r2')

 def test_profile_alias_is_rejected_without_touching_history(self):
  with tempfile.TemporaryDirectory() as tmp:
   base=Path(tmp);root=base/'deployment';root.mkdir();new=package(base/'new','0.172.0-usage-v1-r2');installer.install(root,new)
   profiles=root/'profiles';profiles.mkdir();old=base/'old-history';old.mkdir();(old/'history.jsonl').write_text('retain');(profiles/'0.172.0-usage-v1-r2').symlink_to(old)
   with self.assertRaisesRegex(RuntimeError,'aliases'):installer.activate(root,'0.172.0-usage-v1-r2',base/'empty')
   self.assertEqual((old/'history.jsonl').read_text(),'retain');self.assertFalse((old/'usage-release-profile.json').exists())

 def test_two_installers_serialize_and_leave_one_complete_deployment(self):
  with tempfile.TemporaryDirectory() as tmp:
   base=Path(tmp);root=base/'deployment';root.mkdir();new=package(base/'new','0.172.0-usage-v1-r2');source=base/'user';source.mkdir();(source/'config.toml').write_text('model="test"')
   def install_once():
    with transaction.locked(root):installer.install(root,new);installer.activate(root,'0.172.0-usage-v1-r2',source)
   processes=[multiprocessing.get_context('fork').Process(target=install_once) for _ in range(2)]
   for process in processes:process.start()
   for process in processes:process.join(10);self.assertEqual(process.exitcode,0)
   self.assertEqual(os.readlink(root/'current'),'releases/0.172.0-usage-v1-r2');self.assertEqual(list((root/'releases').glob('.stage-*')),[])
   self.assertEqual(len(list((root/'releases').iterdir())),1)

 def test_missing_execute_bit_is_rejected_before_install_and_activation(self):
  for name in ['codex','codex-code-mode-host']:
   with self.subTest(name=name),tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp);root=base/'deployment';root.mkdir();new=package(base/'new','test-release')
    native=new/'bin/macos-arm64'/name;native.chmod(0o644)
    with self.assertRaisesRegex(RuntimeError,'executable'):installer.install(root,new)
    self.assertFalse((root/'current').exists());self.assertFalse((root/'releases/test-release').exists())

 def test_installed_permission_loss_is_rejected_before_activation(self):
  with tempfile.TemporaryDirectory() as tmp:
   base=Path(tmp);root=base/'deployment';root.mkdir();new=package(base/'new','test-release');installer.install(root,new)
   native=root/'releases/test-release/bin/macos-arm64/codex';native.chmod(0o444)
   with self.assertRaisesRegex(RuntimeError,'executable'):installer.activate(root,'test-release',base/'empty')
   self.assertFalse((root/'current').exists())
