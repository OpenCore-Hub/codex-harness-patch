"""Current-only rejection gates. Synthetic fixtures never establish live compatibility."""
from pathlib import Path
import copy,json,subprocess,sys,tempfile,unittest
from unittest.mock import Mock,patch
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import engine as e

class Gates(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);e._PINNED=False
 def tearDown(self):self.tmp.cleanup();e._PINNED=False
 def fails(self,code,fn,*args,**kwargs):
  with self.assertRaises(e.Failure) as ctx:fn(*args,**kwargs)
  self.assertEqual(ctx.exception.code,code)
 def adapter(self):
  p=e.ROOT/'adapter.json';a=e.read(p)
  for v in a['assets'].values():v['path']=str((p.parent/v['path']).resolve())
  return a
 def changed_adapter(self,change,code):
  a=self.adapter();change(a);p=self.root/'adapter.json';e.write(p,a);self.fails(code,e.load_adapter,p)
 def test_only_one_registry_is_discovered(self):self.assertEqual(e.registry_paths(),[e.ROOT/'adapter.json'])
 def test_build_rejects_low_space_before_creating_output(self):
  out=self.root/'build-never-created'
  with patch.object(e.shutil,'disk_usage',return_value=Mock(free=1)),patch.object(e,'fresh',side_effect=AssertionError('Build output was touched before disk admission')) as fresh,patch.object(e,'command') as command:
   self.fails('INSUFFICIENT_BUILD_SPACE',e.build,e.ROOT/'adapter.json',out,self.root/'target-cache',None,True,1)
   fresh.assert_not_called();command.assert_not_called();self.assertFalse(out.exists())
 def test_zero_matching_tests_do_not_pass(self):self.fails('EMPTY_OR_FAILED_TEST_SUITE',e.test_counts,'test result: ok. 0 passed; 0 failed; 0 ignored;')
 def test_failed_or_missing_test_result_does_not_pass(self):
  for text in ['test result: FAILED. 4 passed; 1 failed; 0 ignored;','all looks fine','test result: ok. 3 passed; 2 failed; 0 ignored;']:
   with self.assertRaises(e.Failure):e.test_counts(text)
 def test_real_test_counts_are_preserved(self):self.assertEqual(e.test_counts('test result: ok. 330 passed; 0 failed; 1 ignored;'),{'passed':330,'failed':0,'ignored':1})
 def test_passing_suite_cannot_hide_a_failed_suite(self):self.fails('EMPTY_OR_FAILED_TEST_SUITE',e.test_counts,'test result: FAILED. 1 passed; 1 failed; 0 ignored;\ntest result: ok. 4 passed; 0 failed; 0 ignored;')
 def test_source_identity_binds_commit_patch_and_recipe_not_location(self):
  a=self.adapter();b=copy.deepcopy(a)
  for v in b['assets'].values():v['path']='/other/location'
  self.assertEqual(e.adapter_id(a),e.adapter_id(b))
  for field in ['base_commit','version']:
   b=copy.deepcopy(a);b[field]='different';self.assertNotEqual(e.adapter_id(a),e.adapter_id(b))
  b=copy.deepcopy(a);b['tests'][0]['args'].append('another_filter');self.assertNotEqual(e.adapter_id(a),e.adapter_id(b))
 def test_legacy_adapter_format_is_rejected(self):self.changed_adapter(lambda a:a.update(format=1),'ADAPTER_FORMAT')
 def test_old_source_same_version_is_rejected(self):self.changed_adapter(lambda a:a.update(base_commit='f'*40),'UNSUPPORTED_SOURCE')
 def test_release_identity_must_match_current_exactly(self):
  for suffix in ['-build-legacy','-build-unknown']:
   self.changed_adapter(lambda a:a.update(release_id=a['release_id']+suffix),'UNSUPPORTED_SOURCE')
 def test_old_version_is_rejected(self):self.changed_adapter(lambda a:a.update(version='0.0.0-not-current'),'UNSUPPORTED_SOURCE')
 def test_old_mcp_structured_key_is_rejected(self):self.changed_adapter(lambda a:a.update(mcp_structured_key='codex_external_model_usage_v1'),'REPORTER_CONTRACT')
 def test_v2_text_marker_is_rejected(self):self.changed_adapter(lambda a:a.update(text_marker='CODEX_EXTERNAL_MODEL_USAGE_V2='),'REPORTER_CONTRACT')
 def test_required_live_case_cannot_be_dropped(self):self.changed_adapter(lambda a:a['required_cases'].pop(),'INCOMPLETE_MATRIX')
 def test_required_raw_usage_test_role_cannot_be_dropped(self):self.changed_adapter(lambda a:a['tests'].pop(),'TEST_RECIPE')
 def test_required_suite_cannot_be_replaced_with_smaller_filter(self):self.changed_adapter(lambda a:a['tests'][0]['args'].append('smaller_filter'),'TEST_RECIPE')
 def test_alternate_schema_path_is_not_a_compatibility_escape(self):self.changed_adapter(lambda a:a.update(schema_path='other.json'),'REPORTER_CONTRACT')
 def test_build_recipe_must_compile_release_binary(self):self.changed_adapter(lambda a:a.update(build_args=['build','--release','--lib']),'BUILD_RECIPE')
 def test_helper_cannot_inherit_another_version(self):self.changed_adapter(lambda a:a.update(helper_declared_version='0.0.0-not-current'),'HELPER_VERSION_MISMATCH')
 def test_unknown_binary_is_rejected_before_execution(self):
  p=self.root/'codex';p.write_text('unknown')
  with patch.object(e,'latest_status',return_value={'binary_sha256':'0'*64}),patch.object(e,'version_of') as version:
   self.fails('UNSUPPORTED_BINARY',e.detect,p);version.assert_not_called()
 def test_known_version_label_does_not_allow_different_bytes(self):
  p=self.root/'codex';p.write_text('codex-cli '+e.read(e.ROOT/'CURRENT.json')['version'])
  with patch.object(e,'latest_status',return_value={'binary_sha256':'0'*64}),patch.object(e,'version_of',return_value=(e.read(e.ROOT/'CURRENT.json')['version'],'same label')) as version:
   self.fails('UNSUPPORTED_BINARY',e.detect,p);version.assert_not_called()
 def test_source_selection_rejects_other_commit(self):
  with patch.object(e,'git_commit',return_value='0'*40):self.fails('UNREGISTERED_COMMIT',e.select_adapter,self.root,'HEAD')
 def test_candidate_cannot_add_an_older_source(self):
  with patch.object(e,'git_commit',return_value='0'*40):self.fails('UNSUPPORTED_SOURCE',e.candidate,self.root,'HEAD',Path('patch'),self.root/'new')
  self.assertFalse((self.root/'new').exists())
 def test_path_escape_is_rejected(self):self.fails('INVALID_PATH',e.relative,self.root,'../outside')
 def test_missing_usage_schema_variant_is_rejected(self):
  variants=[]
  for name in ['commandExecution','mcpToolCall','dynamicToolCall','imageGeneration']:
   props={'type':{'const':name},'usage':{} if name=='imageGeneration' else {'type':['array','null'],'items':True}}
   if name=='dynamicToolCall':props.pop('usage')
   variants.append({'properties':props})
  e.write(self.root/'schema.json',{'anyOf':variants});(self.root/'reporter.rs').write_text('CODEX_EXTERNAL_MODEL_USAGE_V1=')
  self.fails('SCHEMA_CONTRACT',e.contracts,self.root,{'schema_path':'schema.json','reporter_path':'reporter.rs'})
 def test_comment_only_prefix_does_not_satisfy_parser_contract(self):
  e.write(self.root/'schema.json',{'anyOf':[{'properties':{'type':{'const':name},'usage':{} if name=='imageGeneration' else {'type':['array','null'],'items':True}}} for name in ['commandExecution','mcpToolCall','dynamicToolCall','imageGeneration']]})
  (self.root/'reporter.rs').write_text('// CODEX_EXTERNAL_MODEL_USAGE_V1=')
  self.fails('REPORTER_CONTRACT',e.contracts,self.root,{'schema_path':'schema.json','reporter_path':'reporter.rs'})
 def test_changed_build_binary_fails_before_version_execution(self):
  a=self.adapter();(self.root/'bin').mkdir();(self.root/'bin/codex').write_bytes(b'changed');(self.root/'bin/codex-code-mode-host').write_bytes(b'helper')
  r={'state':'built_not_live_verified','adapter_id':e.adapter_id(a),'base_commit':a['base_commit'],'version':a['version'],'binary_sha256':'0'*64,'helper_sha256':'0'*64};e.write(self.root/'build.json',r)
  with patch.object(e,'load_adapter',return_value=(Path('adapter'),a)),patch.object(e,'version_of') as version:self.fails('BUILD_ARTIFACT_CHANGED',e.validate_build,self.root);version.assert_not_called()
 def test_cached_source_rejects_root_cargo_configuration(self):
  source=self.root/'source';(source/'.cargo').mkdir(parents=True);(source/'.cargo/config.toml').write_text('[build]\nrustflags=["--cfg","unexpected"]\n')
  self.fails('EXTRA_BUILD_INPUT',e.verified_source,self.root,{},source)
 def test_cache_parent_named_target_does_not_hide_extra_source(self):
  source=self.root/'target/source';(source/'codex-rs').mkdir(parents=True);(source/'codex-rs/untracked.rs').write_text('untracked')
  self.fails('EXTRA_BUILD_INPUT',e.verified_source,self.root,{},source)
 def test_actual_cargo_output_directory_is_not_a_source_input(self):
  source=self.root/'source';(source/'codex-rs/target').mkdir(parents=True);(source/'codex-rs/target/generated.rs').write_text('generated build output')
  self.assertEqual(e.verified_source(self.root,{},source),source.resolve())
 def live_fixture(self):
  out=self.root/'live';out.mkdir();b={'binary_sha256':'build-hash'};session='fresh';steps=[]
  for case in e.CASES:
   d=out/case;d.mkdir();marker='codex-live-'+session+'-'+case+'-nonce'
   e.write(d/'plan.json',{'case':case,'session':session,'marker':marker,'binary_sha256':'build-hash','prepared_only':False})
   e.write(d/'run.json',{'passed':True,'started_at':11,'ended_at':12,'marker':marker,'binary_sha256':'build-hash'})
   if case=='native-imagegen':(d/'case').mkdir();e.write(d/'case/image-response-0.metadata.json',{'request_timestamp':11.1,'response_timestamp':11.8})
   else:(d/'capture').mkdir();(d/'capture/http-index.jsonl').write_text(json.dumps({'request_timestamp':11.1,'response_timestamp':11.8})+'\n')
   steps.append({'case':case,'started_at':10,'ended_at':13})
  r={'state':'live_verified','required_cases':e.CASES,'session':session,'steps':steps,'build_binding':e.canonical(b),'driver_sha256':e.digest(e.ROOT/'runtime/live_entry.py'),'evidence_verifier_sha256':e.digest(e.ROOT/'runtime/evidence_lib.py'),'evidence_files':e.files_receipt(out)};e.write(out/'live.json',r);return out,b,r
 def live_failure(self,code,change):
  out,b,r=self.live_fixture();change(out,r);r['evidence_files']=e.files_receipt(out);e.write(out/'live.json',r);compare=Mock()
  with patch.object(e,'validate_build',return_value=(self.root,b,{})),patch.object(e,'evidence_module',return_value=compare):self.fails(code,e.validate_live,self.root,out)
  compare.verify_native.assert_not_called();compare.verify_media.assert_not_called()
 def test_partial_live_run_cannot_pass(self):self.live_failure('LIVE_INCOMPLETE',lambda p,r:r.update(state='live_failed_not_verified'))
 def test_duplicate_live_matrix_cannot_pass(self):self.live_failure('LIVE_INCOMPLETE',lambda p,r:r.update(steps=[r['steps'][0]]*5))
 def test_old_driver_cannot_be_selected_as_fallback(self):self.live_failure('LIVE_DRIVER_CHANGED',lambda p,r:r.update(driver_sha256='0'*64))
 def test_old_comparator_cannot_be_selected_as_fallback(self):self.live_failure('LIVE_DRIVER_CHANGED',lambda p,r:r.update(evidence_verifier_sha256='0'*64))
 def test_preparation_cannot_be_promoted_to_real_evidence(self):
  def change(p,r):f=p/'native-imagegen/plan.json';d=e.read(f);d['prepared_only']=True;e.write(f,d)
  self.live_failure('STALE_OR_PREPARED_EVIDENCE',change)
 def test_old_session_cannot_be_reused(self):
  def change(p,r):f=p/'native-imagegen/plan.json';d=e.read(f);d['session']='old';e.write(f,d)
  self.live_failure('STALE_OR_PREPARED_EVIDENCE',change)
 def test_old_http_captures_cannot_be_reused(self):
  def change(p,r):e.write(p/'native-imagegen/case/image-response-0.metadata.json',{'request_timestamp':1,'response_timestamp':2})
  self.live_failure('STALE_HTTP_EVIDENCE',change)
 def test_complete_fresh_matrix_reaches_each_current_comparator(self):
  out,b,r=self.live_fixture()
  def compare(root,binary):
   case=root.name
   return {'case':case,'tool_item_id':'item-'+case,'service_job_id':'job-'+case if case.startswith('video') else None}
  module=Mock();module.verify_native.side_effect=compare;module.verify_media.side_effect=compare
  with patch.object(e,'validate_build',return_value=(self.root,b,{})),patch.object(e,'evidence_module',return_value=module):record,results=e.validate_live(self.root,out)
  self.assertEqual(len(results),5);self.assertEqual(module.verify_native.call_count,1);self.assertEqual(module.verify_media.call_count,4)
 def test_tampered_evidence_fails_before_comparison(self):
  out,b,r=self.live_fixture();(out/'native-imagegen/run.json').write_text('{}')
  with patch.object(e,'validate_build',return_value=(self.root,b,{})):self.fails('LIVE_EVIDENCE_CHANGED',e.validate_live,self.root,out)
 def test_missing_full_live_receipt_remains_unverified(self):
  with patch.object(e,'validate_build',return_value=(self.root,{'version':'v','binary_sha256':'hash'},{})):self.assertEqual(e.status(self.root)['state'],'built_not_live_verified')
 def test_live_receipt_without_exact_build_is_rejected(self):self.fails('BUILD_REQUIRED',e.status,None,self.root/'live')
 def test_partial_live_cannot_trigger_any_promotion(self):
  with patch.object(e,'validate_build',return_value=(self.root,{},{})),patch.object(e,'validate_live',side_effect=e.Failure('LIVE_INCOMPLETE','partial')):self.fails('LIVE_INCOMPLETE',e.promote,self.root,self.root,self.root/'unexpected')
  self.assertFalse((self.root/'unexpected').exists())
 def test_source_checkout_does_not_grant_binary_qualification(self):
  with patch.object(e,'registry_root',return_value=self.root/'external/latest'),patch.object(e,'validate_live') as verify:
   self.fails('NO_QUALIFIED_BUILD',e.latest_status)
  verify.assert_not_called()
  source=e.versions();self.assertFalse(source['binary_qualification_included']);self.assertEqual(source['distribution'],'source_only')
 def test_targeted_scope_is_not_complete_live_evidence(self):
  self.live_failure('LIVE_INCOMPLETE',lambda p,r:r.update(state='deployed_targeted_verified',required_cases=['image-mcp','video-dynamic']))
 def test_python_optimization_cannot_disable_evidence_checks(self):
  r=subprocess.run([sys.executable,'-O',str(e.ROOT/'maintain.py'),'versions'],capture_output=True,text=True)
  self.assertNotEqual(r.returncode,0);self.assertEqual(json.loads(r.stdout)['code'],'PYTHON_OPTIMIZATION_FORBIDDEN')

if __name__=='__main__':unittest.main()
