"""Bound a local acceptance process and clean up its owned process group."""
import os,signal,subprocess,time

def run(command,*,log,cwd=None,env=None,timeout,stop=None):
 child=subprocess.Popen(command,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 deadline=time.monotonic()+timeout
 try:
  while True:
   if stop is not None and stop.is_set():raise InterruptedError('Acceptance cancelled after another phase failed')
   if time.monotonic()>=deadline:raise TimeoutError('Acceptance process exceeded its wall-clock limit')
   try:return child.wait(timeout=min(.25,max(.01,deadline-time.monotonic())))
   except subprocess.TimeoutExpired:pass
 finally:
  # The group belongs exclusively to this invocation. Terminate fixture servers
  # and native descendants as well as the parent on failure, timeout or exit.
  try:os.killpg(child.pid,signal.SIGTERM)
  except ProcessLookupError:pass
  if child.poll() is None:
   try:child.wait(timeout=2)
   except subprocess.TimeoutExpired:pass
  try:os.killpg(child.pid,signal.SIGKILL)
  except ProcessLookupError:pass
  child.wait()
