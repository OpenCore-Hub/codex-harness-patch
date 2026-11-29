from pathlib import Path
import sys,tempfile,json,unittest
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import engine as e
class ReleaseMetadataTests(unittest.TestCase):
 def test_refresh_derives_patch_identity_instead_of_retaining_template(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'codex-0.172.0.patch').write_bytes(b'new exact patch\n');h=e.digest(root/'codex-0.172.0.patch')
   (root/'manifest.json').write_text(json.dumps({'release_id':'candidate','base_version':'0.172.0','base_commit':'commit','source_archive_sha256':'source','platform':'macos-arm64','text_marker':'CODEX_EXTERNAL_MODEL_USAGE_V1=','mcp_structured_key':'codex_external_model_usage_v2','patch_sha256':h}))
   (root/'release-manifest.json').write_text(json.dumps({'release_id':'template','patch_sha256':'stale','files':[]}))
   e.refresh_release_manifest(root,'candidate')
   self.assertEqual(e.read(root/'release-manifest.json')['patch_sha256'],h)
 def test_refresh_rejects_inner_metadata_mismatch(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'codex-0.172.0.patch').write_bytes(b'actual\n')
   (root/'manifest.json').write_text(json.dumps({'release_id':'candidate','base_version':'0.172.0','base_commit':'commit','source_archive_sha256':'source','platform':'macos-arm64','text_marker':'CODEX_EXTERNAL_MODEL_USAGE_V1=','mcp_structured_key':'codex_external_model_usage_v2','patch_sha256':'wrong'}))
   (root/'release-manifest.json').write_text(json.dumps({'release_id':'template','patch_sha256':'wrong','files':[]}))
   with self.assertRaises(e.Failure):e.refresh_release_manifest(root,'candidate')
 def test_both_verifiers_reject_hash_consistent_files_with_stale_metadata(self):
  import importlib.util,os
  from release_fixture import provenance
  spec=importlib.util.spec_from_file_location('strict_installer',Path(e.__file__).parent/'templates/install_release.py');installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);identity=provenance(root,'candidate');bins=root/'bin/macos-arm64';bins.mkdir(parents=True)
   for name in ['codex','codex-code-mode-host']:
    file=bins/name;file.write_bytes(b'synthetic executable');file.chmod(0o755)
   (root/'release-manifest.json').write_text(json.dumps(identity|{'files':[]}));e.refresh_release_manifest(root,'candidate')
   e.verify_inventory(root);installer.verify(root)
   manifest=e.read(root/'release-manifest.json');manifest['patch_sha256']='f'*64;(root/'release-manifest.json').write_text(json.dumps(manifest))
   with self.assertRaises(e.Failure) as caught:e.verify_inventory(root)
   self.assertEqual(caught.exception.code,'RELEASE_METADATA_MISMATCH')
   with self.assertRaisesRegex(ValueError,'metadata mismatch'):installer.verify(root)
if __name__=='__main__':unittest.main()
