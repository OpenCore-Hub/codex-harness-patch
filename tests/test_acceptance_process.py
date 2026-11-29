from pathlib import Path
import subprocess,sys,tempfile,threading,time,unittest
from runtime.acceptance_process import run

class BoundedAcceptanceTests(unittest.TestCase):
 def test_exit_code_and_log_are_preserved(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'log'
   with path.open('wb') as log:code=run([sys.executable,'-c','print("failure evidence");raise SystemExit(3)'],log=log,timeout=10)
   self.assertEqual(code,3);self.assertIn('failure evidence',path.read_text())
 def test_timeout_and_cancellation_terminate_owned_processes(self):
  for cancelled in [False,True]:
   with self.subTest(cancelled=cancelled),tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);flag=root/'pid';stop=threading.Event()
    if cancelled:stop.set()
    command=[sys.executable,'-c','import os,time,pathlib;pathlib.Path('+repr(str(flag))+').write_text(str(os.getpid()));time.sleep(60)']
    with (root/'log').open('wb') as log,self.assertRaises(InterruptedError if cancelled else TimeoutError):run(command,log=log,timeout=.5,stop=stop)
    if flag.exists():
     pid=flag.read_text();status=subprocess.run(['/bin/ps','-p',pid,'-o','stat='],capture_output=True,text=True)
     self.assertTrue(status.returncode!=0 or status.stdout.strip().startswith('Z'))
