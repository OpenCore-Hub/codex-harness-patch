"""Production eligibility must not follow a passed flag or five-case status alone."""
from pathlib import Path
import decimal
import json
import tempfile
import unittest
from unittest.mock import patch
import engine as e
import production_gate as gate

class ProductionGateTests(unittest.TestCase):
 def test_capture_suite_uses_outer_summary_without_reducing_required_tests(self):
  gate.verify_capture_tests('test result: ok. 1 passed; 0 failed;\ntest result: ok. 27 passed; 0 failed;')
  with self.assertRaisesRegex(ValueError,'failed or incomplete'):gate.verify_capture_tests('test result: ok. 27 passed; 0 failed;\ntest result: ok. 1 passed; 0 failed;')
 def test_capture_suite_rejects_any_failed_child_even_if_outer_summary_passes(self):
  with self.assertRaisesRegex(ValueError,'failed or incomplete'):gate.verify_capture_tests('test result: FAILED. 24 passed; 1 failed;\ntest result: ok. 27 passed; 0 failed;')
 def activation_log(self):
  names=[
   'test_kill_each_activation_phase_recovers_without_mixing_history',
   'test_install_copy_failure_leaves_selector_and_launcher_unchanged',
   'test_interrupted_immutable_copy_is_cleaned_before_reinstall',
   'test_profile_alias_is_rejected_without_touching_history',
   'test_two_installers_serialize_and_leave_one_complete_deployment',
   'test_missing_execute_bit_is_rejected_before_install_and_activation',
   'test_installed_permission_loss_is_rejected_before_activation']
  return ''.join(name+' (test_activation_transaction.ActivationTransactions.'+name+') ... ok\n' for name in names)+'\nRan 7 tests in 0.7s\n\nOK\n'
 def test_activation_gate_accepts_current_complete_seven_case_suite(self):
  gate.verify_activation_tests(self.activation_log())
 def test_activation_gate_rejects_old_subset_and_replaced_identity(self):
  text=self.activation_log()
  for changed in [text.replace('Ran 7 tests','Ran 5 tests'),text.replace('test_missing_execute_bit_is_rejected_before_install_and_activation','test_unrelated_case')]:
   with self.subTest(log=changed),self.assertRaises(ValueError):gate.verify_activation_tests(changed)
 def test_activation_gate_rejects_skipped_failed_duplicate_and_forged_summary(self):
  text=self.activation_log()
  for changed in [text.replace('... ok','... skipped (reason)',1),text.replace('... ok','... FAIL',1),text+text,text+'FAILED (failures=1)\n',text.replace('... ok','... ERROR',1),text.replace('ActivationTransactions.test_install_copy_failure_leaves_selector_and_launcher_unchanged','ActivationTransactions.test_other_case',1)]:
   with self.subTest(log=changed),self.assertRaises(ValueError):gate.verify_activation_tests(changed)
 def continuous_fixture(self, root):
  result={'passed':True,'elapsed_seconds':3601,'continuous_host_hour':True,'restart_interval_seconds':3600,'actual_full_native_processes':4,'binary_sha256':'b','sdk_sha256':'s','source_files_sha256':'m','limits_overridden':False,'default_retention_seconds':604800,'ip_egress_denied_by_sandbox':True,'provider_requests':0,'model_turns':0,'completed_history_and_all_restarts_exact':True,'rss_growth_kib':100,'fd_growth':2,'results':[{'passed':True,'calls':720} for i in range(4)]}
  (root/'result.json').write_text(json.dumps(result))
  for i in range(4):
   for generation in [0,1]:
    host=root/('worker-'+str(i)+'-host-'+str(generation));host.mkdir();(host/'binary.json').write_text(json.dumps({'pid':100+i+generation*4,'sha256':'b','time':generation*3601}))
  sample={'spool_entries':100,'spool_bytes':1000,'resources':[{'worker':str(i),'pid':100+i,'rss_kib':10000,'fds':15} for i in range(4)]}
  (root/'samples.jsonl').write_text(''.join(json.dumps(dict(sample,elapsed_seconds=i*20))+'\n' for i in range(180)))
  return {'binary_sha256':'b','source_manifest_sha256':'m'},{'sdk/python/src/openai_codex/usage_reporter.py':'s'}
 def test_continuous_hour_rejects_periodic_restart_even_with_passed_flag(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);build,source=self.continuous_fixture(root);result=gate.read(root/'result.json');result['restart_interval_seconds']=900;(root/'result.json').write_text(json.dumps(result))
   with self.assertRaisesRegex(ValueError,'replaced by restarts'):gate.verify_continuous_hour(root,build,source)
 def test_continuous_hour_rechecks_actual_pids_and_resource_samples(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);build,source=self.continuous_fixture(root);gate.verify_continuous_hour(root,build,source)
   samples=(root/'samples.jsonl').read_text().splitlines();sample=json.loads(samples[-1]);sample['resources'][0]['pid']=999;samples[-1]=json.dumps(sample);(root/'samples.jsonl').write_text('\n'.join(samples)+'\n')
   with self.assertRaisesRegex(ValueError,'replaced or exceeded'):gate.verify_continuous_hour(root,build,source)
 def test_continuous_hour_separates_load_window_from_final_restart(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);build,source=self.continuous_fixture(root);path=root/'samples.jsonl';original=path.read_text();post=json.loads(original.splitlines()[-1]);post['elapsed_seconds']=3601
   for row in post['resources']:row['pid']+=4
   path.write_text(original+json.dumps(post)+'\n');gate.verify_continuous_hour(root,build,source)
   post['elapsed_seconds']=3599;path.write_text(original+json.dumps(post)+'\n')
   with self.assertRaisesRegex(ValueError,'replaced or exceeded'):gate.verify_continuous_hour(root,build,source)
   post['elapsed_seconds']=3601;post['resources'][0]['rss_kib']=1048576;path.write_text(original+json.dumps(post)+'\n')
   with self.assertRaisesRegex(ValueError,'replaced or exceeded'):gate.verify_continuous_hour(root,build,source)
 def test_continuous_hour_rejects_resource_growth_without_loosening_limit(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);build,source=self.continuous_fixture(root);result=gate.read(root/'result.json');result['rss_growth_kib']=262144;(root/'result.json').write_text(json.dumps(result))
   with self.assertRaisesRegex(ValueError,'resource or history'):gate.verify_continuous_hour(root,build,source)
 def test_json_boolean_and_number_are_distinct(self):
  self.assertFalse(gate.exact({'future':[False,None]}, {'future':[0,None]}))
  self.assertFalse(gate.exact(True,1))
 def test_quantity_strings_and_explicit_null_are_not_normalized(self):
  self.assertFalse(gate.exact({'quantity':'0003.00'},{'quantity':'3'}))
  self.assertFalse(gate.exact({'usage':None},{}))
  self.assertTrue(gate.exact({'unit':'future','quantity':'-0.00000000000000001'},{'quantity':'-0.00000000000000001','unit':'future'}))
 def test_existing_usage_v1_is_returned_untouched(self):
  report={'version':'usage.v1','measurements':[{'unit':'custom','quantity':'0003.000'}],'future':{'x':[None,False]}}
  self.assertIs(gate.expected_usage(report),report)
 def test_legacy_provider_comparison_keeps_decimal_precision(self):
  report=gate.expected_usage({'prompt_tokens':'00020','cost':decimal.Decimal('0.000000000000000000012300')})
  self.assertEqual([v['quantity'] for v in report['measurements']],['00020','1.2300E-20'])
 def test_passed_flag_does_not_override_wrong_binary(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'production.json').write_text(json.dumps({'format':'production.v1','passed':True,'binary_sha256':'other','patch_sha256':'patch','files':{}}))
   with self.assertRaisesRegex(ValueError,'another build'):gate.verify(root,{'binary_sha256':'current','patch_sha256':'patch'}, {})
 def test_promotion_requires_production_proof_before_staging(self):
  with patch.object(e,'validate_build',return_value=(Path('/unused'),{},{})),patch.object(e,'validate_live'),patch.object(e.shutil,'copytree') as copy:
   with self.assertRaises(e.Failure) as caught:e.promote('/unused','/unused',Path('/external-state/latest'))
   self.assertEqual(caught.exception.code,'PRODUCTION_EVIDENCE_REQUIRED');copy.assert_not_called()
 def test_five_real_cases_do_not_imply_production_ready(self):
  build={'version':'0.172.0','binary_sha256':'current','helper_sha256':'helper'}
  with patch.object(e,'validate_build',return_value=(Path('/unused'),build,{})),patch.object(e,'validate_live',return_value=({'environment':{}},{})):
   status=e.status('/unused','/unused')
  self.assertTrue(status['full_live_verified']);self.assertFalse(status['production_verified'])

 def test_native_schema_requires_both_profiles(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'result.json').write_text(json.dumps({'passed':True,'binary_sha256':'binary','helper_sha256':'helper','profiles':{'stable':{}}}))
   with self.assertRaisesRegex(ValueError,'Both schema profiles'):
    gate.verify_native_exports(root,'binary','helper',{})
 def test_native_schema_compares_actual_bytes_and_full_file_set(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);profiles={};source={}
   for name in ['stable','experimental']:
    folder=root/('schema-'+name);folder.mkdir();file=folder/'Item.json';file.write_text('{"usage":{"type":"array"}}')
    inventory={'Item.json':gate.digest(file)}
    (root/(name+'-inventory.json')).write_text(json.dumps({'actual':inventory,'expected':inventory}))
    profiles[name]={'precomputed_sha256':name,'files_compared':1,'exact_file_set_and_bytes':True}
    source['codex-rs/app-server-protocol/schema/precomputed/app-server-exports-'+name+'.json.zst']=name
   result={'passed':True,'binary_sha256':'binary','helper_sha256':'helper','profiles':profiles,'schema_files_compared':2,'actual_native_schema_matches_checked_source':True,'steps':[{'step':name,'exit_code':0} for name in ['cli-signature','helper-signature','version','schema-stable','schema-experimental']]}
   (root/'result.json').write_text(json.dumps(result))
   gate.verify_native_exports(root,'binary','helper',source)
   file=root/'schema-stable/Unexpected.json';file.write_text('{}')
   with self.assertRaisesRegex(ValueError,'file set or bytes'):gate.verify_native_exports(root,'binary','helper',source)
   file.unlink();(root/'schema-experimental/Item.json').write_text('{"usage":{"type":"string"}}')
   with self.assertRaisesRegex(ValueError,'file set or bytes'):gate.verify_native_exports(root,'binary','helper',source)
 def mcp_fixture(self):
  baseline={'requiredModes':['m'],'transports':['stdio','official-http'],'schemaVersion':4,'automaticAuthRequired':False,'officialConformance':{'scenarios':{'m':['s']},'authenticationIncluded':True},'checks':{'passing':[],'failing':[]}}
  cases=[]
  for transport in baseline['transports']:
   checks=[]
   for key in ['a','b']:
    check={'name':key,'check_id':key,'source':'official','scenario':'s','status':'PASS','success':True}
    checks.append(check);baseline['checks']['passing'].append({'mode':'m','transport':transport,**check})
   cases.append({'mode':'m','transport':transport,'success':True,'checks':checks})
  report={'schemaVersion':4,'success':True,'summary':{'failed':0},'versionCheck':{'success':True},'modernFeatureEnablement':True,'automaticAuthRequired':False,'officialConformance':baseline['officialConformance'],'cases':cases,'regressionGate':{'success':True,'requiredModes':['m'],'configurationErrors':[],'knownFailures':[],'missingChecks':[],'newFailures':[]},'modeSummaries':[{'mode':'m','checks':{'passed':4,'total':4}}]}
  return report,baseline
 def test_oauth_repeated_observations_do_not_replace_check_identities(self):
  report,baseline=self.mcp_fixture();report['cases'][1]['checks'].append(dict(report['cases'][1]['checks'][0]));report['modeSummaries'][0]['checks']={'passed':5,'total':5}
  result=gate.verify_mcp_matrix(report,baseline)
  self.assertEqual(result['required_identities'],4);self.assertEqual(result['observed_identities'],4);self.assertEqual(result['passed_observations'],5)
 def test_equal_count_cannot_mask_a_missing_required_mcp_assertion(self):
  report,baseline=self.mcp_fixture();report['cases'][1]['checks'][1]=dict(report['cases'][1]['checks'][0])
  with self.assertRaisesRegex(ValueError,'required check identity missing'):gate.verify_mcp_matrix(report,baseline)
 def test_required_mcp_assertion_cannot_be_replaced_by_successful_skip(self):
  report,baseline=self.mcp_fixture();report['cases'][1]['checks'][1]['status']='SKIP'
  with self.assertRaisesRegex(ValueError,'required check identity missing'):gate.verify_mcp_matrix(report,baseline)
 def test_optional_mcp_failure_still_blocks_release(self):
  report,baseline=self.mcp_fixture();report['cases'][1]['checks'].append({'name':'new','check_id':'new','source':'official','scenario':'s','success':False,'status':'FAIL'})
  with self.assertRaisesRegex(ValueError,'raw check failed'):gate.verify_mcp_matrix(report,baseline)
 def test_equal_case_count_cannot_mask_a_missing_transport(self):
  report,baseline=self.mcp_fixture();report['cases'][1]=report['cases'][0]
  with self.assertRaisesRegex(ValueError,'case matrix missing or duplicated'):gate.verify_mcp_matrix(report,baseline)

class ResourceEvidenceTests(unittest.TestCase):
 def samples(self,root,full=False):
  samples=[]
  for i in range(180 if full else 360):
   row={'elapsed_seconds':i*(20 if full else 10),'rss_kib':1024,'open_fds':4}
   if full:row['resources']=[{'worker':str(n),'pid':100+n,'rss_kib':1024,'fds':4} for n in range(4)]
   samples.append(row)
  if full:
   for worker in range(4):
    host=root/('worker-'+str(worker)+'-host-0');host.mkdir();(host/'binary.json').write_text(json.dumps({'pid':100+worker,'sha256':'binary'}))
  self.save(root,samples);return samples
 def save(self,root,samples):(root/'samples.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in samples))
 def test_zero_or_missing_resource_evidence_cannot_pass_a_stable_growth_check(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);rows=self.samples(root);gate.verify_resource_observations(root)
   for field in ['rss_kib','open_fds']:
    changed=[row|{field:0} for row in rows];self.save(root,changed)
    with self.assertRaisesRegex(ValueError,'Invalid capture'):gate.verify_resource_observations(root)
   self.save(root,rows[:10])
   with self.assertRaisesRegex(ValueError,'coverage'):gate.verify_resource_observations(root)
 def test_all_four_full_process_workers_require_valid_observations(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);rows=self.samples(root,True);gate.verify_resource_observations(root,True)
   for row in rows:row['resources']=row['resources'][:3]
   self.save(root,rows)
   with self.assertRaisesRegex(ValueError,'missing a worker'):gate.verify_resource_observations(root,True)

 def test_forged_zero_growth_summary_cannot_hide_actual_pid_growth(self):
  for metric,increase in [('rss_kib',3000),('fds',1)]:
   with self.subTest(metric=metric),tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);rows=self.samples(root,True)
    for index,sample in enumerate(rows):
     for row in sample['resources']:row[metric]+=index*increase
    self.save(root,rows)
    with self.assertRaisesRegex(ValueError,'observed resource growth'):gate.verify_resource_observations(root,True,expected_binary='binary')
 def test_observations_must_belong_to_the_actual_bound_native_hosts(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);rows=self.samples(root,True);rows[0]['resources'][0]['pid']=999;self.save(root,rows)
   with self.assertRaisesRegex(ValueError,'observed PID'):gate.verify_resource_observations(root,True,expected_binary='binary')
   with self.assertRaisesRegex(ValueError,'binary binding'):gate.verify_resource_observations(root,True,expected_binary='other')
