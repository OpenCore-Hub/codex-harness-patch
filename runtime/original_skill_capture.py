"""Observe real OpenRouter responses, without creating usage reports or editing success responses."""
from pathlib import Path
import hashlib,json,os,time
from mitmproxy import http
BASE=Path(__file__).resolve().parent
def running(): (BASE/'proxy-ready').write_text(str(time.time()))
def request(flow):
 if flow.request.pretty_host!='openrouter.ai':return
 if flow.request.method=='POST':
  kind='gpt-image' if '/images/' in flow.request.path else 'ai-creator-talking-head-video'
  out=BASE/kind/'http';out.mkdir(parents=True,exist_ok=True)
  sentinel=out/'generation-post-attempted'
  config=json.loads((BASE/'capture-config.json').read_text())
  try:body=json.loads(flow.request.content)
  except ValueError:body={}
  expected_model='black-forest-labs/flux.2-klein-4b' if kind=='gpt-image' else 'tbc/mischief-1'
  if sentinel.exists() or flow.request.path not in ('/api/v1/images/generations','/api/v1/videos') or config['marker'] not in body.get('prompt','') or body.get('model')!=expected_model:
   (out/'additional-post-blocked').write_text(str(time.time()))
   flow.response=http.Response.make(409,b'Additional generation forbidden by single-call acceptance')
   return
  with sentinel.open('x') as f:f.write(str(time.time()));f.flush();os.fsync(f.fileno())
def response(flow):
 if flow.request.pretty_host!='openrouter.ai':return
 path=flow.request.path
 if not (path.startswith('/api/v1/images/') or path.startswith('/api/v1/videos')):return
 kind='gpt-image' if '/images/' in path else 'ai-creator-talking-head-video'
 out=BASE/kind/'http';out.mkdir(parents=True,exist_ok=True);name=flow.id
 raw=flow.response.content
 (out/(name+'.response.body')).write_bytes(raw)
 (out/(name+'.request.body')).write_bytes(flow.request.content or b'')
 row={'id':name,'method':flow.request.method,'url':flow.request.pretty_url,'status':flow.response.status_code,'response_body':name+'.response.body','response_sha256':hashlib.sha256(raw).hexdigest(),'request_body':name+'.request.body','request_sha256':hashlib.sha256(flow.request.content or b'').hexdigest(),'time':time.time()}
 with (out/'index.jsonl').open('a') as f:f.write(json.dumps(row)+'\n');f.flush()
