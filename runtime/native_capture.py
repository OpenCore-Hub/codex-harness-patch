from pathlib import Path
from mitmproxy import http
import json,time,hashlib
OUT=Path(__file__).parent
MARK='CURRENT_NATIVE_MARKER'
def append(name,value):
    with (OUT/name).open('a') as f:f.write(json.dumps(value)+'\n')
def running(): (OUT/'proxy-ready').write_text(str(time.time()))
def request(flow):
    path=flow.request.path.split('?',1)[0]
    append('http-index.jsonl',{'host':flow.request.host,'path':path,'time':time.time(),'flow_id':flow.id})
    if path.endswith('/responses'):
        try: body=json.loads(flow.request.content)
        except Exception:return
        for item in body.get('input',[]):
            if isinstance(item,dict) and item.get('type') in ('custom_tool_call_output','function_call_output'):
                output=item.get('output','')
                if 'LIVE_RESULT_'+MARK in str(output):
                    append('actual-tool-outputs.jsonl',{'flow_id':flow.id,'time':time.time(),'item':item})
def response(flow):
    path=flow.request.path.split('?',1)[0]
    if not path.endswith(('/images/generations','/images/edits')):return
    try: req=json.loads(flow.request.content)
    except Exception:return
    if MARK not in req.get('prompt',''):return
    stem='image-response-'+str(time.time_ns())
    raw=flow.response.raw_content or b''; body=flow.response.content or b''
    (OUT/(stem+'.raw.bin')).write_bytes(raw);(OUT/(stem+'.body.json')).write_bytes(body)
    try: obj=json.loads(body)
    except Exception:obj={}
    meta={'flow_id':flow.id,'host':flow.request.host,'path':path,'status':flow.response.status_code,'request_prompt':req.get('prompt'),'request_timestamp':flow.request.timestamp_start,'response_timestamp':flow.response.timestamp_end,'headers':{k:v for k,v in flow.response.headers.items() if k.lower() in ('content-type','content-encoding','x-request-id','x-codex-imagegen-request-id')},'raw_sha256':hashlib.sha256(raw).hexdigest(),'decoded_sha256':hashlib.sha256(body).hexdigest(),'raw_body_bytes':len(raw),'decoded_body_bytes':len(body),'usage':obj.get('usage'),'generation_ids':[x.get('generation_id') for x in obj.get('data',[])]}
    (OUT/(stem+'.metadata.json')).write_text(json.dumps(meta,indent=2))
    print('CAPTURED '+json.dumps(meta),flush=True)
