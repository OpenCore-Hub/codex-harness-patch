"""Pinned upstream V8 setup uses source-bound checksums and external cache."""
from pathlib import Path
import contextlib,hashlib,io,json,os,tempfile,tomllib,unittest
from unittest.mock import patch
import build_dependencies as d

class Dependencies(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve();self.source=self.root/'source';self.cache=self.root/'cache'
  (self.source/'codex-rs').mkdir(parents=True);(self.source/'third_party/v8').mkdir(parents=True)
  (self.source/'codex-rs/Cargo.lock').write_text('[[package]]\nname="v8"\nversion="152.2.0"\n')
  self.archive='librusty_v8_ptrcomp_sandbox_release_aarch64-apple-darwin.a.gz';self.binding='src_binding_ptrcomp_sandbox_release_aarch64-apple-darwin.rs';self.manifest='rusty_v8_ptrcomp_sandbox_release_aarch64-apple-darwin.sha256'
  self.assets={self.archive:b'synthetic static dependency',self.binding:b'synthetic binding'}
  self.assets[self.manifest]=''.join(hashlib.sha256(b).hexdigest()+'  '+n+'\n' for n,b in self.assets.items()).encode()
  self.trusted=self.source/'third_party/v8/rusty_v8_152_2_0_release_manifests.sha256';self.trusted.write_text(hashlib.sha256(self.assets[self.manifest]).hexdigest()+'  '+self.manifest+'\n')
  self.environment=patch.dict(os.environ,{'CODEX_HARNESS_DEPENDENCY_CACHE':str(self.cache)});self.environment.start()
  self.fetches=[]
  def fetch(request,timeout):
   self.assertEqual(timeout,60);name=request.full_url.rsplit('/',1)[1];self.fetches.append(name);response=io.BytesIO(self.assets[name]);response.url=request.full_url;return response
  self.transport=patch.object(d.urllib.request,'urlopen',side_effect=fetch);self.transport.start()
 def tearDown(self):self.transport.stop();self.environment.stop();self.tmp.cleanup()
 def prepare(self,offline=False):return d.prepare(self.source,self.root/'project',offline)
 def test_downloads_manifest_then_exact_assets_and_reuses_verified_cache(self):
  env,receipt=self.prepare();self.assertEqual(self.fetches,[self.manifest,self.archive,self.binding]);self.assertEqual(Path(env['RUSTY_V8_ARCHIVE']).read_bytes(),self.assets[self.archive]);self.assertEqual(env['RUSTY_V8_ARCHIVE_SHA256'],hashlib.sha256(self.assets[self.archive]).hexdigest())
  self.fetches.clear();env2,receipt2=self.prepare(True);self.assertEqual(env,env2);self.assertEqual(self.fetches,[]);self.assertTrue(receipt2['offline'])
 def test_interrupted_download_is_cleaned_under_cache_lock(self):
  self.prepare();cache=self.cache/'v8-152.2.0-aarch64-apple-darwin';partial=cache/'.dependency-download-interrupted';partial.write_bytes(b'partial')
  self.prepare(True);self.assertFalse(partial.exists())
 def test_wrong_manifest_hash_rejects_before_any_binary_download(self):
  self.assets[self.manifest]+=b'changed'
  with self.assertRaises(d.DependencyError) as ctx:self.prepare()
  self.assertEqual(ctx.exception.code,'DEPENDENCY_HASH_MISMATCH');self.assertEqual(self.fetches,[self.manifest])
 def test_wrong_asset_hash_does_not_publish_or_accept_bytes(self):
  self.assets[self.archive]=b'corrupt'
  with self.assertRaises(d.DependencyError) as ctx:self.prepare()
  self.assertEqual(ctx.exception.code,'DEPENDENCY_HASH_MISMATCH');self.assertFalse((self.cache/'v8-152.2.0-aarch64-apple-darwin'/self.archive).exists())
 def test_corrupt_cache_does_not_silently_replace_or_fallback(self):
  env,_=self.prepare();Path(env['RUSTY_V8_ARCHIVE']).write_bytes(b'changed');self.fetches.clear()
  with self.assertRaises(d.DependencyError) as ctx:self.prepare()
  self.assertEqual(ctx.exception.code,'DEPENDENCY_HASH_MISMATCH');self.assertEqual(self.fetches,[])
 def test_offline_missing_dependency_never_downloads(self):
  with self.assertRaises(d.DependencyError) as ctx:self.prepare(True)
  self.assertEqual(ctx.exception.code,'DEPENDENCY_MISSING_OFFLINE');self.assertEqual(self.fetches,[])
 def test_dependency_cannot_be_stored_in_project(self):
  with patch.dict(os.environ,{'CODEX_HARNESS_DEPENDENCY_CACHE':str(self.root/'project/cache')}):
   with self.assertRaises(d.DependencyError) as ctx:self.prepare()
  self.assertEqual(ctx.exception.code,'OUTPUT_IN_SOURCE_PROJECT');self.assertEqual(self.fetches,[])
 def test_checksum_parser_rejects_duplicate_paths_and_path_escape(self):
  for text in ['f'*64+'  ../escape\n',('f'*64+'  same\n')*2,'x  file\n']:
   with self.assertRaises(d.DependencyError):d.checksums(text.encode())
 def test_physical_download_limit_removes_partial(self):
  p=self.root/'too-large'
  with self.assertRaises(d.DependencyError) as ctx:d.download('https://example.invalid/'+self.archive,p,hashlib.sha256(self.assets[self.archive]).hexdigest(),1)
  self.assertEqual(ctx.exception.code,'DEPENDENCY_TOO_LARGE');self.assertFalse(p.exists());self.assertEqual(list(self.root.glob('.dependency-download-*')),[])

if __name__=='__main__':unittest.main()
