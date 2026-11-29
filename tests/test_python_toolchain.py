from pathlib import Path
import json,os,subprocess,sys,tempfile,unittest
from unittest.mock import patch
from runtime.python_toolchain import python_tools

class PythonToolchainTests(unittest.TestCase):
 def test_child_python3_uses_current_supported_interpreter(self):
  with tempfile.TemporaryDirectory() as tmp:
   tools=python_tools(Path(tmp)/'tools');env=os.environ|{'PATH':str(tools)+os.pathsep+'/usr/bin:/bin'}
   actual=subprocess.check_output(['python3','-I','-c','import sys;print(sys.executable)'],env=env,text=True).strip()
   self.assertEqual(Path(actual).resolve(),Path(sys.executable).resolve())
   self.assertGreaterEqual(json.loads((tools/'toolchain.json').read_text())['python_version'][:2],[3,12])
 def test_unsupported_interpreter_fails_before_output(self):
  with tempfile.TemporaryDirectory() as tmp,patch('runtime.python_toolchain.subprocess.check_output',return_value='[3,9,6]'):
   out=Path(tmp)/'tools'
   with self.assertRaisesRegex(ValueError,'3.12'):python_tools(out)
   self.assertFalse(out.exists())
 def test_existing_toolchain_is_not_overwritten(self):
  with tempfile.TemporaryDirectory() as tmp:
   out=Path(tmp)/'tools';python_tools(out);before=(out/'toolchain.json').read_bytes()
   with self.assertRaises(FileExistsError):python_tools(out)
   self.assertEqual((out/'toolchain.json').read_bytes(),before)
