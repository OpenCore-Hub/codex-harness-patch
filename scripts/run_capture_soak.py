from pathlib import Path
import hashlib,json,os,subprocess,time,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from process_resources import observe
import argparse
p=argparse.ArgumentParser();p.add_argument('--build',type=Path,required=True);p.add_argument('--capture-module',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
out=a.out.resolve();out.mkdir(exist_ok=False);tmp=out/'tmp';tmp.mkdir(mode=0o700)
source=a.build.resolve()/'check/source';binary=a.capture_module.resolve()/'capture-tests'
sha=lambda p:hashlib.file_digest(p.open('rb'),'sha256').hexdigest()
files=[source/'codex-rs/core/src'/name for name in ['usage_capture.rs','usage_capture_limits.rs','usage_capture_tests.rs','usage_marker_capture.rs']]+[source/'sdk/python/src/openai_codex/usage_reporter.py',binary]
binding={str(p):sha(p) for p in files};(out/'binding.json').write_text(json.dumps(binding,indent=2))
(out/'observer-executed.py').write_bytes(Path(__file__).read_bytes())
start=time.monotonic();wall=time.time();samples=[]
with (out/'test.log').open('wb') as log:
 child=subprocess.Popen([str(binary),'usage_capture::tests::usage_capture_long_soak','--exact','--ignored','--nocapture'],stdout=log,stderr=subprocess.STDOUT,env=os.environ|{'TMPDIR':str(tmp),'CARGO_MANIFEST_DIR':str(source/'codex-rs/core')})
 (out/'process.json').write_text(json.dumps({'pid':child.pid,'binary':str(binary),'started_at':wall},indent=2))
 with (out/'samples.jsonl').open('w') as stream:
  while child.poll() is None:
   if 'panicked' in (out/'test.log').read_text():
    subprocess.run(['/usr/bin/sample',str(child.pid),'1','-file',str(out/'panic.sample.txt')],capture_output=True,timeout=10)
    child.terminate();break
   try:resource=observe(child.pid)
   except ValueError:
    if child.poll() is not None:break
    child.terminate();child.wait(timeout=10);raise
   paths=[p for p in tmp.rglob('*') if p.is_file()]
   retained=0
   for path in paths:
    try:retained+=path.stat().st_size
    except FileNotFoundError:pass
   row={'elapsed_seconds':round(time.monotonic()-start,3),'rss_kib':resource['rss_kib'],'open_fds':resource['fds'],'retained_bytes':retained,'retained_files':len(paths)}
   samples.append(row);stream.write(json.dumps(row)+'\n');stream.flush();os.fsync(stream.fileno())
   time.sleep(10)
 elapsed=time.monotonic()-start;code=child.wait()
stable=[s for s in samples if s['elapsed_seconds']>=60]
result={'passed':code==0 and elapsed>=3600 and bool(stable),'exit_code':code,'elapsed_seconds':elapsed,'started_at':wall,'completed_at':time.time(),'producers':4,'configured_retention_seconds':2,'report_payloads_compared_exactly':code==0,'source_binding_unchanged':all(sha(Path(p))==v for p,v in binding.items()),'max_rss_kib':max(s['rss_kib'] for s in samples),'max_fds':max(s['open_fds'] for s in samples),'max_retained_bytes':max(s['retained_bytes'] for s in samples)}
if stable:
 result['rss_growth_kib']=max(s['rss_kib'] for s in stable)-min(s['rss_kib'] for s in stable)
 result['fd_growth']=max(s['open_fds'] for s in stable)-min(s['open_fds'] for s in stable)
 result['passed']=result['passed'] and result['rss_growth_kib']<65536 and result['fd_growth']<32
result['passed']=result['passed'] and result['source_binding_unchanged']
(out/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));raise SystemExit(0 if result['passed'] else 1)
