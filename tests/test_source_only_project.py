"""Source-only migration must neither import old binaries nor grant qualification."""
from pathlib import Path
import io,json,os,tarfile,tempfile,unittest
from unittest.mock import patch
import engine as e
import repository_policy

class SourceOnly(unittest.TestCase):
 def test_adapter_has_no_binary_asset_or_historical_release_id(self):
  _,a=e.load_adapter(e.ROOT/'adapter.json')
  self.assertEqual(set(a['assets']),{'source','patch'});self.assertEqual(a['release_id'],'codex-patch-0.172.0-20261129-2');self.assertEqual(a['release_id'],e.read(e.ROOT/'TOOL.json')['release_tag'])
  current=e.read(e.ROOT/'CURRENT.json');self.assertNotIn('binary_sha256',current);self.assertNotIn('helper_sha256',current)
 def test_build_recipe_compiles_cli_and_helper_from_source(self):
  _,a=e.load_adapter(e.ROOT/'adapter.json');args=a['build_args']
  self.assertIn(['-p','codex-cli'],[args[i:i+2] for i in range(len(args))]);self.assertIn(['-p','codex-code-mode-host'],[args[i:i+2] for i in range(len(args))])
  for name in ['codex','codex-code-mode-host']:self.assertIn(['--bin',name],[args[i:i+2] for i in range(len(args))])
 def test_helper_may_not_reappear_as_an_asset(self):
  a=e.read(e.ROOT/'adapter.json');a['assets']['helper']={'path':'unused','sha256':'unused'}
  for role in ['source','patch']:a['assets'][role]['path']=str(e.ROOT/a['assets'][role]['path'])
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'adapter.json';e.write(p,a)
   with self.assertRaises(e.Failure) as ctx:e.load_adapter(p)
   self.assertEqual(ctx.exception.code,'ASSET_MISMATCH')
 def test_outputs_caches_state_and_packages_cannot_enter_source_project(self):
  with self.assertRaises(e.Failure) as ctx:e.fresh(e.ROOT/'generated-artifact')
  self.assertEqual(ctx.exception.code,'OUTPUT_IN_SOURCE_PROJECT')
  with patch.dict(os.environ,{'CODEX_HARNESS_STATE':str(e.ROOT/'runtime-state')}):
   with self.assertRaises(e.Failure) as ctx:e.registry_root()
  self.assertEqual(ctx.exception.code,'INVALID_STATE_ROOT')
  for call in [lambda:e.checked(e.ROOT/'adapter.json','/unused',git_cache=e.ROOT/'git-cache'),lambda:e.build(e.ROOT/'adapter.json','/unused',target_dir=e.ROOT/'target')]:
   with self.assertRaises(e.Failure) as ctx:call()
   self.assertEqual(ctx.exception.code,'OUTPUT_IN_SOURCE_PROJECT')
 def fixture(self,root):
  (root/'source').mkdir()
  with tarfile.open(root/'source/source.tar.gz','w:gz') as t:
   member=tarfile.TarInfo('README.md');member.size=6;t.addfile(member,io.BytesIO(b'source'))
 def test_repository_policy_rejects_binary_and_evidence_files(self):
  for name in ['bin/codex','evidence/result.json','production/production.json','build.json','capture.jsonl','source/extra.tar.gz']:
   with self.subTest(name=name),tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);self.fixture(root);p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'forbidden generated artifact')
    with self.assertRaisesRegex(ValueError,'Generated, binary or unsupported'):repository_policy.verify(root)
 def test_repository_policy_rejects_credentials_and_symlinks(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);self.fixture(root);p=root/'README.md';p.write_text('sk-or-v1-'+'a'*64)
   with self.assertRaisesRegex(ValueError,'Credential-shaped'):repository_policy.verify(root)
   p.unlink();p.symlink_to('/dev/null')
   with self.assertRaisesRegex(ValueError,'symlinks'):repository_policy.verify(root)
 def test_archived_credential_is_rejected_even_at_a_known_fixture_path(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'source').mkdir()
   with tarfile.open(root/'source/source.tar.gz','w:gz') as t:
    data=('sk-or-v1-'+'a'*64).encode();member=tarfile.TarInfo('codex-rs/core/src/shell_snapshot_tests.rs');member.size=len(data);t.addfile(member,io.BytesIO(data))
   with self.assertRaisesRegex(ValueError,'Credential-shaped'):repository_policy.verify(root)
 def test_binary_cannot_disguise_itself_as_python_source(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);self.fixture(root);(root/'fake.py').write_bytes(b'\x7fELF\x00binary')
   with self.assertRaisesRegex(ValueError,'disguised binary'):repository_policy.verify(root)
 def test_assembly_uses_only_templates_and_the_new_source_build(self):
  import shutil
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);build=root/'build';(build/'bin').mkdir(parents=True)
   for name in ['codex','codex-code-mode-host']:
    path=build/'bin'/name;path.write_bytes(('synthetic fixture '+name).encode());path.chmod(0o755)
   sdk=build/'check/source/sdk/python/src/openai_codex/usage_reporter.py';sdk.parent.mkdir(parents=True);shutil.copy2(e.ROOT/'sdk/usage_reporter.py',sdk)
   (build/'check/adapter').mkdir();shutil.copy2(e.ROOT/'patches/codex-0.172.0.patch',build/'check/adapter/usage.patch')
   e.write(build/'check/source-files.json',{'sdk/python/src/openai_codex/usage_reporter.py':e.digest(sdk)})
   live=root/'live';live.mkdir();e.write(live/'live.json',{'results':[]})
   record={'binary_sha256':e.digest(build/'bin/codex'),'helper_sha256':e.digest(build/'bin/codex-code-mode-host'),'tests':[]}
   adapter=e.read(e.ROOT/'adapter.json');package=root/'package'
   with patch.object(e,'validate_build',return_value=(build,record,adapter)),patch.object(e,'validate_live') as validate:
    result=e.assemble_release(build,live,package)
   validate.assert_called_once_with(build,live)
   self.assertEqual(result['release_id'],'codex-patch-0.172.0-20261129-2');e.verify_inventory(package)
   self.assertEqual((package/'bin/macos-arm64/codex').read_bytes(),(build/'bin/codex').read_bytes())
   self.assertEqual((package/'bin/macos-arm64/codex-code-mode-host').read_bytes(),(build/'bin/codex-code-mode-host').read_bytes())
   self.assertEqual((package/'sdk/usage_reporter.py').read_bytes(),sdk.read_bytes())
   self.assertEqual((package/'install_release.py').read_bytes(),(e.ROOT/'templates/install_release.py').read_bytes())
 def test_missing_external_qualification_cannot_install_or_detect(self):
  with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'CODEX_HARNESS_STATE':tmp}):
   for operation in [e.latest_status,e.detect,e.install]:
    with self.assertRaises(e.Failure) as ctx:operation()
    self.assertEqual(ctx.exception.code,'NO_QUALIFIED_BUILD')
 def test_existing_source_archive_and_patch_are_exact_pinned_inputs(self):
  current=e.read(e.ROOT/'CURRENT.json')
  self.assertEqual(e.digest(e.ROOT/'source/source.tar.gz'),current['asset_hashes']['source']);self.assertEqual(e.digest(e.ROOT/'patches/codex-0.172.0.patch'),current['asset_hashes']['patch'])

if __name__=='__main__':unittest.main()
