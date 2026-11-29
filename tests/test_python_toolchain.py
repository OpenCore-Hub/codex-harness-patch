from pathlib import Path
import json,os,subprocess,sys,tempfile,unittest,venv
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

 def test_interpreter_entry_is_not_resolved_out_of_a_virtualenv(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);venv=root/'venv/bin';venv.mkdir(parents=True);entry=venv/'python';entry.symlink_to(Path(sys.executable).resolve())
   with patch('runtime.python_toolchain.subprocess.check_output',return_value='[3,14,7]') as process:tools=python_tools(root/'tools',entry)
   self.assertEqual(process.call_args.args[0][0],str(entry));self.assertIn(str(entry),(tools/'python3').read_text())

 def test_real_virtualenv_prefix_and_imports_survive_the_launcher(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);home=root/'venv with spaces';venv.EnvBuilder(with_pip=False).create(home);entry=home/'bin/python'
   tools=python_tools(root/'tools',entry);env=os.environ|{'PATH':str(tools)+os.pathsep+'/usr/bin:/bin'}
   command=['-I','-c','import json,sys;print(json.dumps([sys.prefix,sys.path]))']
   direct=json.loads(subprocess.check_output([str(entry),*command],text=True));child=json.loads(subprocess.check_output(['python3',*command],env=env,text=True))
   self.assertEqual(child,direct);self.assertEqual(Path(child[0]).resolve(),home.resolve())
