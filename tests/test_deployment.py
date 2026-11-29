"""Synthetic rejection tests; real installation is checked separately."""
from pathlib import Path
import json,sys,tempfile,unittest
from unittest.mock import patch
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import engine as e
from release_fixture import provenance

class Deployment(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve();self.tool=self.root/'tool';self.install=self.root/'installation';self.release_id='0.172.0-usage-v1-r2';self.package=self.install/'releases'/self.release_id;self.registry=self.root/'state/latest/release';self.profile=self.install/'profiles'/self.release_id
  self.package.mkdir(parents=True);self.registry.mkdir(parents=True);self.profile.mkdir(parents=True)
  self.entry=self.install/'codex';self.launcher=b'#!/bin/sh\nprintf "codex-cli 0.172.0\\n"\n';self.entry.write_bytes(self.launcher);self.entry.chmod(0o755);(self.registry/'launch_release.py').write_bytes(self.launcher)
  (self.package/'bin/macos-arm64').mkdir(parents=True);self.native=self.package/'bin/macos-arm64/codex';self.native.write_bytes(self.launcher);self.native.chmod(0o755);self.helper=self.native.with_name('codex-code-mode-host');self.helper.write_bytes(b'known helper');self.helper.chmod(0o755);(self.package/'sdk').mkdir();(self.package/'sdk/usage_reporter.py').write_bytes(b'known sdk')
  identity=provenance(self.package,self.release_id)
  manifest={'release_id':self.release_id,'history_contract':'current-test-profile','files':[{'path':str(p.relative_to(self.package)),'bytes':p.stat().st_size,'sha256':e.digest(p)} for p in sorted(self.package.rglob('*')) if p.is_file()]}
  manifest.update(identity)
  e.write(self.package/'release-manifest.json',manifest);e.write(self.registry/'release-manifest.json',manifest);(self.install/'current').symlink_to(Path('releases')/self.release_id,target_is_directory=True);e.write(self.profile/'usage-release-profile.json',{'release_id':self.release_id,'history_contract':manifest['history_contract']})
  self.current={'state':'live_verified_exact_artifacts','production_verified':True,'release_id':self.release_id,'version':'0.172.0','binary_sha256':e.digest(self.native),'helper_sha256':e.digest(self.helper)};self.rootpatch=patch.object(e,'ROOT',self.tool);self.latestpatch=patch.object(e,'latest_status',return_value=self.current);self.rootpatch.start();self.latestpatch.start();self.statepatch=patch.object(e,'registry_root',return_value=self.registry.parent);self.statepatch.start()
 def tearDown(self):self.statepatch.stop();self.latestpatch.stop();self.rootpatch.stop();self.tmp.cleanup();e._PINNED=False
 def failure(self,code,fn,*args):
  with self.assertRaises(e.Failure) as caught:fn(*args)
  self.assertEqual(caught.exception.code,code)
 def test_default_detection_resolves_selector_and_own_profile(self):
  with patch.object(e.shutil,'which',return_value=str(self.entry)):
   result=e.detect();self.assertEqual(result['binary'],str(self.native));self.assertEqual(result['profile'],str(self.profile))
 def test_status_checks_actual_default_not_only_the_registry(self):
  with patch.object(e.shutil,'which',return_value=str(self.entry)):
   self.entry.write_bytes(b'unknown launcher');self.failure('UNSUPPORTED_BINARY',e.status)
 def test_modified_launcher_never_executes(self):
  sentinel=self.root/'executed';self.entry.write_text('#!/bin/sh\ntouch '+str(sentinel)+'\n')
  with patch.object(e,'version_of') as version:self.failure('UNSUPPORTED_BINARY',e.detect,self.entry);version.assert_not_called()
  self.assertFalse(sentinel.exists())
 def test_actual_selector_failure_is_not_hidden_by_native_version(self):
  bad=b'#!/bin/sh\nexit 7\n';self.entry.write_bytes(bad);(self.registry/'launch_release.py').write_bytes(bad)
  self.failure('VERSION_COMMAND_FAILED',e.detect,self.entry)
 def test_different_helper_is_rejected_before_execution(self):
  self.helper.write_bytes(b'other helper')
  with patch.object(e,'version_of') as version:self.failure('UNSUPPORTED_HELPER',e.detect,self.entry);version.assert_not_called()
 def test_nonexecutable_helper_is_rejected_before_execution(self):
  self.helper.chmod(0o644)
  with patch.object(e,'version_of') as version:self.failure('RELEASE_NOT_EXECUTABLE',e.detect,self.entry);version.assert_not_called()
 def test_wrong_history_contract_never_executes(self):
  e.write(self.profile/'usage-release-profile.json',{'release_id':self.release_id,'history_contract':'other'})
  with patch.object(e,'version_of') as version:self.failure('UNSUPPORTED_PROFILE',e.detect,self.entry);version.assert_not_called()
 def test_missing_profile_marker_is_rejected(self):
  (self.profile/'usage-release-profile.json').unlink();self.failure('UNSUPPORTED_PROFILE',e.detect,self.entry)
 def test_changed_sdk_is_not_a_supported_installation(self):
  (self.package/'sdk/usage_reporter.py').write_bytes(b'corrupt sdk')
  with patch.object(e,'version_of') as version:self.failure('RELEASE_HASH_CHANGED',e.detect,self.entry);version.assert_not_called()
 def test_untracked_installed_file_is_rejected(self):
  (self.package/'extra.py').write_text('unexpected');self.failure('RELEASE_FILE_SET_CHANGED',e.detect,self.entry)
 def test_duplicate_inventory_entry_is_rejected(self):
  manifest=e.read(self.package/'release-manifest.json');manifest['files'].append(manifest['files'][0]);e.write(self.package/'release-manifest.json',manifest);self.failure('RELEASE_FILE_SET_CHANGED',e.verify_inventory,self.package)
 def test_symlinked_inventory_is_rejected(self):
  p=self.package/'sdk/usage_reporter.py';p.unlink();p.symlink_to(self.helper);self.failure('RELEASE_FILE_SET_CHANGED',e.verify_inventory,self.package)
 def test_different_rebuild_cannot_install_without_fresh_live_promotion(self):
  with patch.object(e,'validate_build',return_value=(self.root,{'binary_sha256':'other','helper_sha256':self.current['helper_sha256']},{})),patch.object(e,'command') as command:
   self.failure('BUILD_NOT_CURRENT',e.install,self.root/'other',self.root/'build');command.assert_not_called()
 def test_installation_inside_tool_bundle_is_rejected(self):self.failure('INVALID_INSTALL_ROOT',e.install,self.tool/'installed')
 def test_install_root_alias_cannot_escape_bundle_guard(self):
  with patch.object(e,'ROOT',self.tool/'nonexistent'/'..'),patch.object(e,'command') as command:
   self.failure('INVALID_INSTALL_ROOT',e.install,self.tool/'installed');command.assert_not_called()
 def test_unpinned_runtime_module_is_rejected(self):
  runtime=self.tool/'runtime';runtime.mkdir(parents=True);(runtime/'known.py').write_text('known');(runtime/'unexpected.py').write_text('extra');e.write(self.tool/'PINNED.json',{'files':{'runtime/known.py':e.digest(runtime/'known.py')}});e._PINNED=False;self.failure('PIN_MISMATCH',e.pins)

if __name__=='__main__':unittest.main()
