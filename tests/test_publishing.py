"""Publication must preserve an unchanged installed artifact manifest."""
from pathlib import Path
import json,sys,tempfile,unittest
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import engine as e
from release_fixture import provenance

class Publishing(unittest.TestCase):
 def test_candidate_tool_flags_change_only_after_complete_production_verification(self):
  tool={'production_qualified':False,'full_live_verified_for_current_binary':False,'qualification_scope':'candidate'};current={'release_id':'current-test-release','binary_sha256':'current'}
  with self.assertRaises(e.Failure):e.qualified_tool_metadata(tool,current,{'passed':False})
  self.assertFalse(tool['production_qualified'])
  qualified=e.qualified_tool_metadata(tool,current,{'passed':True});self.assertTrue(qualified['production_qualified']);self.assertTrue(qualified['full_live_verified_for_current_binary']);self.assertEqual(qualified['current'],current);self.assertFalse(tool['production_qualified'])
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.asset=self.root/'asset';self.asset.write_bytes(b'known bytes');self.path=self.root/'release-manifest.json'
  identity=provenance(self.root,'current');self.original=identity|{'files':[{'path':str(p.relative_to(self.root)),'sha256':e.digest(p),'bytes':p.stat().st_size} for p in sorted(self.root.rglob('*')) if p.is_file()]};self.path.write_text(json.dumps(self.original,separators=(', ', ': ')))
 def tearDown(self):self.tmp.cleanup()
 def test_qualification_only_promotion_preserves_exact_manifest_bytes(self):
  before=self.path.read_bytes();sha=e.refresh_release_manifest(self.root,'current');self.assertEqual(self.path.read_bytes(),before);self.assertEqual(sha,e.digest(self.path))
 def test_changed_artifact_is_rehashed(self):
  self.asset.write_bytes(b'new bytes');e.refresh_release_manifest(self.root,'current');self.assertEqual(next(v['sha256'] for v in e.read(self.path)['files'] if v['path']=='asset'),e.digest(self.asset));self.assertNotEqual(e.read(self.path),self.original)
 def test_changed_release_identity_is_written(self):
  inner=e.read(self.root/'manifest.json');inner['release_id']='current-build-new';e.write(self.root/'manifest.json',inner)
  e.refresh_release_manifest(self.root,'current-build-new');self.assertEqual(e.read(self.path)['release_id'],'current-build-new')

if __name__=='__main__':unittest.main()
