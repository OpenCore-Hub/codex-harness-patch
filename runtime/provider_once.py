"""Auditable producer. No generation POST retry; secrets read from a private file."""
from pathlib import Path
import argparse, base64, decimal, hashlib, json, os, ssl, sys, time, urllib.request, urllib.parse
p=argparse.ArgumentParser();p.add_argument('--config',required=True);a=p.parse_args()
c=json.loads(Path(a.config).read_text());out=Path(c['output']);out.mkdir(parents=True,exist_ok=True)
if list(out.glob('request-*.attempted')):raise RuntimeError('This invocation already attempted a provider request; recover its original evidence/job, do not resubmit')
reporter=None
if c.get('transport')=='socket':
 sys.path.insert(0,c['sdk']);from usage_reporter import Reporter
 reporter=Reporter.from_env()
if reporter:reporter.ensure_ready()
ctx=ssl.create_default_context();ctx.load_verify_locations(cafile=c['ca'])
class SafeRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,newurl):
  if urllib.parse.urlsplit(newurl).scheme!='https':raise RuntimeError('Insecure media redirect rejected')
  redirected=super().redirect_request(req,fp,code,msg,headers,newurl)
  if urllib.parse.urlsplit(newurl).netloc.lower()!=urllib.parse.urlsplit(req.full_url).netloc.lower():redirected.remove_header('Authorization')
  return redirected
opener=urllib.request.build_opener(urllib.request.ProxyHandler({'https':c['proxy']}),urllib.request.HTTPSHandler(context=ctx),SafeRedirect())
key=Path(c['credential_file']).read_text().strip()
meta={'pid':os.getpid(),'replay':False,'generation_posts':0,'http':[],'reports':[],'started_at':time.time()}
def save(): (out/'producer.json').write_text(json.dumps(meta,indent=2))
def request(method,url,body=None,label='response',binary=False):
 if not url.startswith('https://openrouter.ai/api/v1/'):raise RuntimeError('Unexpected API origin')
 if method=='POST':
  with (out/('request-'+str(meta['generation_posts'])+'.attempted')).open('x') as attempted:
   attempted.write(str(time.time()));attempted.flush();os.fsync(attempted.fileno())
  meta['generation_posts']+=1
  if meta['generation_posts']>c.get('requests',1):raise RuntimeError('Generation retry forbidden')
  save()
 req=urllib.request.Request(url,data=None if body is None else json.dumps(body).encode(),method=method,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
 try:
  with opener.open(req,timeout=180) as r: raw=r.read();status=r.status;final_url=r.geturl()
 except Exception as e:
  if hasattr(e,'read'):(out/(label+'.error.body')).write_bytes(e.read())
  meta['failure']={'type':type(e).__name__,'status':getattr(e,'code',None)};save();raise RuntimeError('Provider request failed; original request will not be repeated') from None
 (out/(label+'.body')).write_bytes(raw)
 meta['http'].append({'method':method,'url':url,'status':status,'final_url':final_url,'body':label+'.body','sha256':hashlib.sha256(raw).hexdigest(),'time':time.time()});save()
 return raw if binary else json.loads(raw,parse_float=decimal.Decimal)
def envelope(usage):
 # This is the explicit OpenRouter adapter, not the Harness or a generic mapper.
 if usage.get('version')=='usage.v1':return usage
 measurements=[]
 for key,metric,unit in [('prompt_tokens','input_tokens','token'),('completion_tokens','output_tokens','token'),('total_tokens','total_tokens','token'),('cost','cost','USD')]:
  if key not in usage:continue
  value=usage[key]
  if isinstance(value,bool) or not isinstance(value,(int,decimal.Decimal,str)):raise RuntimeError('Unsupported OpenRouter measurement type')
  measurements.append({'metric':metric,'unit':unit,'quantity':value if isinstance(value,str) else str(value)})
 return {'version':'usage.v1','measurements':measurements}
for index in range(c.get('requests',1)):
 body=dict(c['request'])
 if c.get('first_frame'):
  data=base64.b64encode(Path(c['first_frame']).read_bytes()).decode()
  body['frame_images']=[{'type':'image_url','image_url':{'url':'data:image/png;base64,'+data},'frame_type':'first_frame'}]
 obj=request('POST',c['endpoint'],body,label=f'{index}-submit')
 if c.get('kind')=='video':
  job=obj['id'];meta['job_id']=job;save();deadline=time.monotonic()+900;poll=0
  while obj.get('status')!='completed':
   if obj.get('status') in ('failed','cancelled','expired'):raise RuntimeError('Original video job failed; no retry')
   if time.monotonic()>deadline:raise RuntimeError('Original job unresolved; query original job before any new generation')
   time.sleep(4);poll+=1;obj=request('GET',c['endpoint']+'/'+job,label=f'{index}-poll-{poll}')
 usage=obj.get('usage')
 if not isinstance(usage,dict):raise RuntimeError('No provider usage returned')
 report=envelope(usage)
 if not report['measurements']:raise RuntimeError('No documented scalar measurements available')
 meta['reports'].append(report);save()
 if reporter:meta.setdefault('acknowledgments',[]).append(reporter.report(report));save()
 else:print('CODEX_EXTERNAL_MODEL_USAGE_V1='+json.dumps(report,separators=(',',':')),flush=True)
 if c.get('kind')=='video':
  video=request('GET',c['endpoint']+'/'+job+'/content?index=0',label=f'{index}-media',binary=True)
  assert b'ftyp' in video[:64], 'Provider content is not MP4'
  (out/'generated.mp4').write_bytes(video)
 if c.get('kind')=='image':
  image=base64.b64decode(obj['data'][0]['b64_json']);(out/'generated.png').write_bytes(image)
 if c.get('noise'):print('x'*c['noise'],flush=True)
meta['completed_at']=time.time();save()
(out/'ready').write_text('acknowledged')
if c.get('wait_after_ack'):
 while True:time.sleep(1)
sys.exit(c.get('exit_code',0))
