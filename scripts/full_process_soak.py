"""Wall-clock soak of four actual app-server hosts; deny all IP egress."""
from pathlib import Path
import argparse,concurrent.futures,hashlib,json,os,shlex,subprocess,sys,threading,time,traceback
sys.dont_write_bytecode=True
w=Path(__file__).resolve().parents[1];sys.path.insert(0,str(w/'runtime'))
# Only the test launcher is wrapped. The product and acceptance assertions are unchanged.
source=(w/'runtime/app_client.py').read_text().replace("subprocess.Popen([str(binary),'app-server'","subprocess.Popen(['/usr/bin/sandbox-exec','-p','(version 1)(allow default)(deny network-outbound (remote ip \\\"*:*\\\"))',str(binary),'app-server'")
namespace={};exec(compile(source,'egress_blocked_app_client.py','exec'),namespace);Client=namespace['Client']
p=argparse.ArgumentParser();p.add_argument('--build',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--seconds',type=int,default=3600);p.add_argument('--restart-seconds',type=int,default=900);a=p.parse_args()
assert a.seconds>=3600,'Full qualification requires an actual hour'
assert a.restart_seconds>=900,'Recovery cadence may not replace the long workload'
if not (a.build/'build.json').is_file():raise SystemExit('A completed current build is required')
out=a.out.resolve();out.mkdir(exist_ok=False);home=out/'home';home.mkdir();assert not (home/'usage-limits.json').exists()
meta=json.loads((a.build/'build.json').read_text());binary=(a.build/'bin/codex').resolve();sdk=(a.build/'check/source/sdk/python/src/openai_codex/usage_reporter.py').resolve();sha=lambda p:hashlib.file_digest(p.open('rb'),'sha256').hexdigest();assert sha(binary)==meta['binary_sha256']
(out/'observer-executed.py').write_bytes(Path(__file__).read_bytes());(out/'app-client-executed.py').write_text(source)
producer=out/'producer.py';producer.write_text('''import json,os,sys,tempfile
sys.dont_write_bytecode=True
channel=sys.argv[1];reports=json.loads(sys.argv[2]);tempfile.tempdir=sys.argv[4]
if channel=='socket':
 sys.path.insert(0,sys.argv[3]);from usage_reporter import Reporter
 r=Reporter.from_env();r.ensure_ready()
fd=2 if channel=='stderr' else 1
for i,value in enumerate(reports):
 if channel=='socket':assert r.report(value)==i
 else:os.write(fd,('CODEX_EXTERNAL_MODEL_USAGE_V1='+json.dumps(value,ensure_ascii=False)+('\\n' if i<3 else '')).encode())
 if i==0 and sys.argv[5]=='noisy':os.write(fd,b'x'*1300000+b'\\n')
''')
started=time.monotonic();deadline=started+a.seconds;guard=threading.Lock();status={};expected={};stop=threading.Event();samples=[]
def begin_workload():
 global started,deadline
 started=time.monotonic();deadline=started+a.seconds
barrier=threading.Barrier(4,action=begin_workload)
def write(name,value):
 dest=out/name;tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n');os.replace(tmp,dest)
def current_history(c,thread,turn=None):
 values=[];cursor=None
 while True:
  page=c.rpc('thread/items/list',{'threadId':thread,'limit':100,**({'turnId':turn} if turn else {}),**({'cursor':cursor} if cursor else {})})
  values.extend(v['item'] for v in page['data']);cursor=page.get('nextCursor')
  if not cursor:return {v['id']:v for v in values if v['type']=='commandExecution'}
def worker(index):
 c=None;iteration=0;restarts=0;next_restart=started+a.restart_seconds;own={};thread=None
 try:
  def connect():
   nonlocal c
   c=Client(binary,home,out/f'worker-{index}-host-{restarts}',['-c','notify=[]']);assert json.loads((c.out/'binary.json').read_text())['sha256']==meta['binary_sha256']
   with guard:status[index]={'pid':c.process.pid,'calls':iteration,'reports':iteration*4,'restarts':restarts,'running':True}
  connect();thread=c.rpc('thread/start',{'cwd':str(out),'ephemeral':False,'approvalPolicy':'never','sandbox':'read-only'})['thread']['id']
  barrier.wait(timeout=60);next_restart=started+a.restart_seconds
  while time.monotonic()<deadline and not stop.is_set():
   cycle=time.monotonic();channel=['stdout','stderr','socket'][iteration%3]
   report={'version':'usage.v1','measurements':[{'metric':'custom_render','unit':'秒','quantity':'0001.00000000000000001'}],'worker':index,'iteration':iteration,'future':[None,False]};reports=[report,None,[],report]
   c.rpc('thread/shellCommand',{'threadId':thread,'command':shlex.join([sys.executable,'-B',str(producer),channel,json.dumps(reports,ensure_ascii=False),str(sdk.parent),str(home),'noisy' if iteration%20==0 else 'quiet']),'timeoutMs':30000})
   done=c.wait(lambda v:v.get('method')=='turn/completed',timeout=60);assert done['params']['turn']['status']=='completed'
   item=next(v['params']['item'] for v in reversed(c.pending) if v.get('method')=='item/completed' and v.get('params',{}).get('item',{}).get('type')=='commandExecution')
   assert item['exitCode']==0 and item['usage']==reports,{'worker':index,'iteration':iteration,'item':item}
   latest=c.rpc('thread/items/list',{'threadId':thread,'limit':2,'sortDirection':'desc'});saved=next(v['item'] for v in latest['data'] if v['item']['id']==item['id']);assert saved['usage']==reports
   own[item['id']]=reports;c.pending.clear();iteration+=1
   with guard:status[index].update(calls=iteration,reports=iteration*4)
   if time.monotonic()>=next_restart:
    c.close(kill=index==0 and restarts==0);restarts+=1;connect();c.rpc('thread/resume',{'threadId':thread,'excludeTurns':True})
    restored=current_history(c,thread);assert set(restored)==set(own) and all(restored[k]['usage']==v for k,v in own.items());c.pending.clear();next_restart+=a.restart_seconds
   stop.wait(max(0,5-(time.monotonic()-cycle)))
  c.close();restarts+=1;connect();c.rpc('thread/resume',{'threadId':thread,'excludeTurns':True});restored=current_history(c,thread)
  assert set(restored)==set(own) and all(restored[k]['usage']==v for k,v in own.items());c.pending.clear()
  with guard:expected[str(index)]={'thread':thread,'items':own};status[index].update(passed=True,running=False)
  return {'worker':index,'passed':True,'calls':iteration,'reports':iteration*4,'restarts':restarts}
 except BaseException:
  stop.set()
  with guard:status[index]={'passed':False,'error':traceback.format_exc(),'calls':iteration,'running':False}
  raise
 finally:
  if c:c.close()

def monitor():
 while not stop.wait(20):
  with guard:snapshot=json.loads(json.dumps(status))
  resource=[]
  for worker_id,s in snapshot.items():
   if not s.get('running'):continue
   try:
    pid=s['pid'];rss=int(subprocess.check_output(['/bin/ps','-p',str(pid),'-o','rss='],text=True).strip());fd=subprocess.run(['/usr/sbin/lsof','-p',str(pid),'-F','f'],capture_output=True,text=True)
    if fd.returncode!=0:continue
    descriptors=sum(v[1:].isdigit() for v in fd.stdout.splitlines() if v.startswith('f'))
    assert rss<1024*1024 and descriptors<256,(rss,descriptors)
    resource.append({'worker':worker_id,'pid':pid,'rss_kib':rss,'fds':descriptors})
   except (ValueError,subprocess.CalledProcessError,ProcessLookupError):continue
  spool=home/'usage-spool';files=list(spool.rglob('*')) if spool.exists() else [];size=0
  for entry in files:
   try:
    if entry.is_file():size+=entry.stat().st_size
   except FileNotFoundError:pass
  sample={'elapsed_seconds':time.monotonic()-started,'workers':snapshot,'resources':resource,'spool_entries':len(files),'spool_bytes':size}
  assert len(files)<50000 and size<256*1024*1024
  samples.append(sample)
  with (out/'samples.jsonl').open('a') as f:f.write(json.dumps(sample)+'\n')
  write('progress.json',sample)

monitor_error=[]
def safe_monitor():
 try:monitor()
 except BaseException:
  monitor_error.append(traceback.format_exc());stop.set()
monitor_thread=threading.Thread(target=safe_monitor,daemon=True);monitor_thread.start();results=[];error=None
try:
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
  futures=[pool.submit(worker,i) for i in range(4)]
  for future in futures:results.append(future.result())
except BaseException:error=traceback.format_exc()
finally:stop.set();monitor_thread.join(30)
if monitor_error:error=(error or '')+'\n'.join(monitor_error)
elapsed=time.monotonic()-started
write('expected-items.json',expected)
by_pid={}
for sample in samples:
 for row in sample['resources']:by_pid.setdefault(row['pid'],[]).append(row)
rss_growth=max((max(r['rss_kib'] for r in rows[3:])-min(r['rss_kib'] for r in rows[3:]) for rows in by_pid.values() if len(rows)>4),default=0)
fd_growth=max((max(r['fds'] for r in rows[3:])-min(r['fds'] for r in rows[3:]) for rows in by_pid.values() if len(rows)>4),default=0)
passed=not error and len(results)==4 and all(v['passed'] and v['calls']>=100 for v in results) and elapsed>=a.seconds and rss_growth<256*1024 and fd_growth<32 and sha(binary)==meta['binary_sha256'] and not (home/'usage-limits.json').exists() and bool(samples)
result={'passed':passed,'error':error,'elapsed_seconds':elapsed,'restart_interval_seconds':a.restart_seconds,'continuous_host_hour':a.restart_seconds>=a.seconds,'binary_sha256':meta['binary_sha256'],'sdk_sha256':sha(sdk),'default_retention_seconds':604800,'limits_overridden':False,'actual_full_native_processes':4,'model_turns':0,'provider_requests':0,'ip_egress_denied_by_sandbox':True,'results':results,'rss_growth_kib':rss_growth,'fd_growth':fd_growth,'max_spool_entries':max((s['spool_entries'] for s in samples),default=0),'max_spool_bytes':max((s['spool_bytes'] for s in samples),default=0),'completed_history_and_all_restarts_exact':not error,'source_files_sha256':sha(a.build/'check/source-files.json')}
write('result.json',result);print(json.dumps(result));raise SystemExit(0 if passed else 1)
