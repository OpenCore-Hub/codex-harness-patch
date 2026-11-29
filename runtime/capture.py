"""Independent external HTTP capture. Never rewrites successful responses or emits usage."""
from pathlib import Path
from mitmproxy import http
import hashlib,json,os,time
OUT=Path(__file__).resolve().parent
CONFIG=json.loads((OUT/'capture-config.json').read_text())
def running():(OUT/'proxy-ready').write_text(str(time.time()))
def request(flow):
 if flow.request.host!='openrouter.ai':return
 path=flow.request.path.split('?',1)[0]
 if flow.request.method=='POST' and path in ['/api/v1/images','/api/v1/images/generations','/api/v1/videos']:
  sentinel=OUT/'generation-post-attempted'
  try:body=json.loads(flow.request.content)
  except ValueError:body={}
  if sentinel.exists() or CONFIG['marker'] not in body.get('prompt',''):
   (OUT/'blocked-generations').write_text(str(time.time()))
   flow.response=http.Response.make(409,b'Additional or unbound generation blocked');return
  with sentinel.open('x') as f:f.write(str(time.time()));f.flush();os.fsync(f.fileno())
def response(flow):
 if flow.request.host!='openrouter.ai' or not flow.request.path.startswith(('/api/v1/images','/api/v1/videos')):return
 raw=flow.response.raw_content or b'';body=flow.response.content or b'';name=flow.id
 for suffix,data in [('request',flow.request.content or b''),('raw',raw),('body',body)]:(OUT/(name+'.'+suffix)).write_bytes(data)
 row={'id':name,'method':flow.request.method,'url':flow.request.pretty_url,'status':flow.response.status_code,'request_timestamp':flow.request.timestamp_start,'response_timestamp':flow.response.timestamp_end,'request_file':name+'.request','request_sha256':hashlib.sha256(flow.request.content or b'').hexdigest(),'raw_file':name+'.raw','raw_sha256':hashlib.sha256(raw).hexdigest(),'body_file':name+'.body','body_sha256':hashlib.sha256(body).hexdigest()}
 with (OUT/'http-index.jsonl').open('a') as f:f.write(json.dumps(row)+'\n');f.flush()
