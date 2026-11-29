"""Fail closed when process resource measurements are unavailable."""
import subprocess

def observe(pid):
 try:
  ps=subprocess.run(['/bin/ps','-p',str(pid),'-o','rss='],capture_output=True,text=True,timeout=10)
  fd=subprocess.run(['/usr/sbin/lsof','-a','-p',str(pid),'-Ff'],capture_output=True,text=True,timeout=10)
 except (OSError,subprocess.TimeoutExpired):raise ValueError('Process resource observation unavailable') from None
 if ps.returncode or fd.returncode:raise ValueError('Process resource observation failed')
 try:rss=int(ps.stdout.strip())
 except ValueError:raise ValueError('Invalid process RSS observation') from None
 count=sum(line[1:].isdigit() for line in fd.stdout.splitlines() if line.startswith('f'))
 if rss<=0 or count<=0:raise ValueError('Missing process resource observation')
 return {'rss_kib':rss,'fds':count}

def active_worker(status,worker,pid):
 # Monitor snapshots cross JSON and therefore have string worker keys.
 current=status.get(int(worker),{})
 return current.get('pid')==pid and current.get('running') is True
