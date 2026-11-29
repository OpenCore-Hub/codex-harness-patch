"""Minimal auditable app-server JSON-RPC client. Records no process environment."""
from pathlib import Path
import hashlib,json,os,queue,subprocess,threading,time
class Client:
 def __init__(self,binary,home,out,extra=(),proxy=None,ca=None,launch_prefix=()):
  self.out=Path(out);self.out.mkdir(parents=True,exist_ok=True);self.q=queue.Queue();self.seq=0;self.pending=[]
  self.events=(self.out/'events.jsonl').open('ab');self.err=(self.out/'stderr.log').open('ab')
  env=os.environ.copy();env['CODEX_HOME']=str(home)
  env['NO_PROXY']='localhost,127.0.0.1'
  if proxy:env.update(HTTPS_PROXY=proxy,HTTP_PROXY=proxy)
  if ca:env.update(CODEX_CA_CERTIFICATE=str(ca),SSL_CERT_FILE=str(ca))
  self.process=subprocess.Popen([*launch_prefix,str(binary),'app-server','-c','features.plugins=false','-c','features.image_generation=false','-c','features.code_mode_only=false','-c','features.code_mode=false',*extra],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.err)
  (self.out/'binary.json').write_text(json.dumps({'path':str(binary),'sha256':hashlib.file_digest(open(binary,'rb'),'sha256').hexdigest(),'pid':self.process.pid,'time':time.time()},indent=2))
  def read():
   for line in self.process.stdout:
    self.events.write(line);self.events.flush()
    try:self.q.put(json.loads(line))
    except ValueError:pass
   self.q.put(None)
  self.reader=threading.Thread(target=read,daemon=True);self.reader.start()
  self.rpc('initialize',{'clientInfo':{'name':'production_usage_acceptance','version':'1'},'capabilities':{'experimentalApi':True}})
  self.send({'method':'initialized','params':{}})
  actual=Path(subprocess.check_output(['/bin/ps','-p',str(self.process.pid),'-o','comm='],text=True).strip())
  (self.out/'binary.json').write_text(json.dumps({'path':str(actual),'requested_entry':str(binary),'sha256':hashlib.file_digest(actual.open('rb'),'sha256').hexdigest(),'pid':self.process.pid,'time':time.time()},indent=2))
 def send(self,value):
  self.process.stdin.write((json.dumps(value)+'\n').encode());self.process.stdin.flush()
 def rpc(self,method,params,timeout=180):
  self.seq+=1;identifier=self.seq;self.send({'id':identifier,'method':method,'params':params});deadline=time.monotonic()+timeout
  while time.monotonic()<deadline:
   value=self.q.get(timeout=max(.01,deadline-time.monotonic()))
   if value is None:raise RuntimeError('app-server exited')
   if value.get('id')==identifier and 'method' not in value:
    if 'error' in value:raise RuntimeError(json.dumps(value['error']))
    (self.out/(str(identifier)+'-'+method.replace('/','_')+'.json')).write_text(json.dumps(value,indent=2));return value['result']
   self.pending.append(value)
  raise TimeoutError(method)
 def wait(self,predicate,timeout=180):
  deadline=time.monotonic()+timeout
  while time.monotonic()<deadline:
   for i,value in enumerate(self.pending):
    if predicate(value):return self.pending.pop(i)
   value=self.q.get(timeout=max(.01,deadline-time.monotonic()))
   if value is None:raise RuntimeError('app-server exited')
   if predicate(value):return value
   self.pending.append(value)
  raise TimeoutError('notification')
 def close(self,kill=False):
  if self.process.poll() is None:
   if kill:self.process.kill()
   else:self.process.terminate()
   try:self.process.wait(timeout=10)
   except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
  self.reader.join(timeout=5);self.events.close();self.err.close()
