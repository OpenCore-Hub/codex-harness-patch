from pathlib import Path
import json,tempfile,unittest
import sdk_source_binding as binding

class SdkSourceBindingTests(unittest.TestCase):
 def fixture(self,root):
  source=root/'source';build=root/'build';(build/'check').mkdir(parents=True)
  file=source/'sdk/typescript/tests/original.test.ts';file.parent.mkdir(parents=True);file.write_text('original assertion')
  files={'sdk/typescript/tests/original.test.ts':binding.digest(file)}
  (build/'check/source-files.json').write_text(json.dumps(files));return source,build,files
 def test_current_test_sources_are_frozen_and_reverified(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);source,build,files=self.fixture(root);snapshot=root/'snapshot'
   self.assertEqual(binding.freeze(source,build,snapshot),files);binding.verify(snapshot,files)
   (source/'sdk/typescript/tests/original.test.ts').write_text('changed assertion')
   binding.verify(snapshot,files)
   with self.assertRaisesRegex(ValueError,'source changed'):binding.verify(source,files)
 def test_extra_test_cannot_replace_an_existing_case_by_equal_pass_count(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);source,build,files=self.fixture(root);(source/'sdk/typescript/tests/extra.test.ts').write_text('extra')
   with self.assertRaisesRegex(ValueError,'catalog changed'):binding.freeze(source,build,root/'snapshot')
   self.assertFalse((root/'snapshot').exists())
 def test_missing_source_is_rejected_without_a_snapshot(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);source,build,files=self.fixture(root);(source/'sdk/typescript/tests/original.test.ts').unlink()
   with self.assertRaises(FileNotFoundError):binding.freeze(source,build,root/'snapshot')
   self.assertFalse((root/'snapshot').exists())

 def test_preferred_public_conformance_shadow_is_rejected(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);source,build,files=self.fixture(root);shadow=source/'public/scripts/mcp_conformance';shadow.mkdir(parents=True);(shadow/'run_codex_compliance.py').write_text('raise SystemExit(0)')
   with self.assertRaisesRegex(ValueError,'shadow'):binding.freeze(source,build,root/'snapshot')
   self.assertFalse((root/'snapshot').exists())
