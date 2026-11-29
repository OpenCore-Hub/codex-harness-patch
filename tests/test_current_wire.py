"""Offline wire tests for the single current driver; no supplier calls."""
from pathlib import Path
import ast,contextlib,decimal,io,json,runpy,subprocess,sys,tempfile,types,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]

class CurrentWire(unittest.TestCase):
 def mcp(self,marker):
  with tempfile.TemporaryDirectory() as tmp:
   out=Path(tmp)/'provider';config=Path(tmp)/'config.json';config.write_text(json.dumps({'output':str(out)}))
   requests=[{'jsonrpc':'2.0','id':i,'method':'tools/call','params':{'name':'generate_once','arguments':{}}} for i in [1,2]]
   child=types.SimpleNamespace(stdout=(marker+'\n').encode(),returncode=0)
   output=io.StringIO()
   with patch.object(sys,'argv',['media_mcp.py',str(config)]),patch.object(sys,'stdin',io.StringIO('\n'.join(map(json.dumps,requests)))),contextlib.redirect_stdout(output),patch.object(subprocess,'run',return_value=child) as run:
    runpy.run_path(str(ROOT/'runtime/media_mcp.py'),run_name='__main__')
   self.assertEqual(run.call_count,1)
   return [json.loads(line) for line in output.getvalue().splitlines()]
 def test_current_mcp_reports_exact_object_and_blocks_second_generation(self):
  payload={'version':'usage.v1','measurements':[{'metric':'video_duration','unit':'second','quantity':'0003.00000000000000000000'}],'future':{'x':[None,False]}}
  rows=self.mcp('CODEX_EXTERNAL_MODEL_USAGE_V1='+json.dumps(payload))
  self.assertEqual(rows[0]['result']['structuredContent'],{'codex_external_model_usage_v2':payload})
  self.assertFalse(rows[0]['result']['isError']);self.assertTrue(rows[1]['result']['isError'])
 def test_old_v2_text_marker_is_not_a_fallback(self):
  rows=self.mcp('CODEX_EXTERNAL_MODEL_USAGE_V2={"usage":{}}')
  self.assertTrue(rows[0]['result']['isError']);self.assertNotIn('structuredContent',rows[0]['result'])
 def envelope(self,value):
  source=(ROOT/'runtime/provider_once.py').read_text();tree=ast.parse(source);function=next(v for v in tree.body if isinstance(v,ast.FunctionDef) and v.name=='envelope')
  module=ast.Module(body=[function],type_ignores=[]);namespace={'decimal':decimal};exec(compile(module,'explicit_openrouter_adapter','exec'),namespace)
  return namespace['envelope'](value)
 def test_openrouter_adapter_preserves_precision_and_uses_only_declared_units(self):
  report=self.envelope({'prompt_tokens':'00020','cost':decimal.Decimal('0.000000000000123400'),'duration_seconds':3,'other_cost':8,'is_byok':False})
  self.assertEqual(report,{'version':'usage.v1','measurements':[{'metric':'input_tokens','unit':'token','quantity':'00020'},{'metric':'cost','unit':'USD','quantity':'1.23400E-13'}]})
 def test_existing_usage_v1_is_not_remapped(self):
  payload={'version':'usage.v1','measurements':[{'metric':'seconds','unit':'s','quantity':'0003.000'}]}
  self.assertIs(self.envelope(payload),payload)

if __name__=='__main__':unittest.main()
