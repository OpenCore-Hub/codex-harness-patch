"""Current opaque-JSON contract comparisons, independent of producer conversion code."""
from pathlib import Path
import base64,decimal,hashlib,json,subprocess,sys
try:from usage_exact import exact
except ImportError:from runtime.usage_exact import exact
if sys.flags.optimize:raise RuntimeError('Python optimization is forbidden')
def read(p):return json.loads(Path(p).read_text())
def rows(p):return [json.loads(v) for v in Path(p).read_text().splitlines()]
def sha(data):return hashlib.sha256(data).hexdigest()
def find_item(value,item_id,usage):
 if isinstance(value,dict):return (value.get('id')==item_id and 'usage' in value and exact(value['usage'],usage)) or any(find_item(v,item_id,usage) for v in value.values())
 return isinstance(value,list) and any(find_item(v,item_id,usage) for v in value)
def verify_media(root,expected_binary_sha):
 root=Path(root);d=root/'case';run=read(d/'result.json');plan=read(root/'plan.json');producer=read(d/'provider/producer.json');config=read(d/'config.json')
 case=plan['case'];kind,transport=case.split('-');typ='mcpToolCall' if transport=='mcp' else 'dynamicToolCall'
 assert run['passed'] and run['case']==case and producer['generation_posts']==1 and producer['replay'] is False and 'completed_at' in producer
 assert read(d/'live/binary.json')['sha256']==expected_binary_sha
 captures=rows(root/'capture/http-index.jsonl');assert not (root/'capture/blocked-generations').exists()
 posts=[r for r in captures if r['method']=='POST'];assert len(posts)==1
 assert posts[0]['status']==(200 if kind=='image' else 202)
 posted=read(root/'capture'/posts[0]['request_file']);assert posted['model']==config['request']['model'] and plan['marker'] in posted['prompt']
 for capture in captures:
  for field,filefield in [('request_sha256','request_file'),('raw_sha256','raw_file'),('body_sha256','body_file')]:assert sha((root/'capture'/capture[filefield]).read_bytes())==capture[field]
 for http in producer['http']:
  raw=(d/'provider'/http['body']).read_bytes();assert sha(raw)==http['sha256']
  matches=[v for v in captures if v['method']==http['method'] and v['body_sha256']==http['sha256']];assert matches
 terminal=[v for v in producer['http'] if v['body'].endswith('.body') and '-media' not in v['body']][-1]
 response=json.loads((d/'provider'/terminal['body']).read_text(),parse_float=decimal.Decimal)
 usage=response['usage'];assert isinstance(usage,dict)
 if usage.get('version')=='usage.v1':expected=usage
 else:
  expected={'version':'usage.v1','measurements':[{'metric':metric,'unit':unit,'quantity':value if isinstance(value,str) else str(value)} for key,metric,unit in [('prompt_tokens','input_tokens','token'),('completion_tokens','output_tokens','token'),('total_tokens','total_tokens','token'),('cost','cost','USD')] if key in usage for value in [usage[key]]]}
 assert expected['version']=='usage.v1' and expected['measurements']
 assert all(isinstance(m['quantity'],str) for m in expected['measurements'])
 assert exact(producer['reports'],[expected])
 item=read(d/'completed-item.json');restored=read(d/'restored-item.json');assert item['id']==restored['id']==run['item_id'] and item['type']==typ
 assert exact(item['usage'],[expected]) and exact(restored['usage'],[expected])
 events=rows(d/'live/events.jsonl');completed=[e['params']['item'] for e in events if e.get('method')=='item/completed' and e.get('params',{}).get('item',{}).get('id')==item['id']];assert len(completed)==1 and exact(completed[0]['usage'],[expected])
 observed=next(v for v in captures if v['body_sha256']==terminal['sha256'])
 assert item['startedAtMs']/1000<=posts[0]['request_timestamp']<observed['response_timestamp']<=item['completedAtMs']/1000
 if transport=='mcp':
  returned=read(d/'provider/mcp-result.json');assert not returned['isError']
  assert exact(returned['structuredContent']['codex_external_model_usage_v2'],expected)
  assert exact(item['result']['structuredContent'],returned['structuredContent']) and exact(item['result']['content'],returned['content'])
 else:
  returned=read(d/'dynamic-result.json');assert returned['success'] and item['success'] and exact(returned['contentItems'],item['contentItems'])
  text=returned['contentItems'][0]['text'];assert text.startswith('CODEX_EXTERNAL_MODEL_USAGE_V1=') and exact(json.loads(text.split('=',1)[1]),expected)
 assert any(find_item(read(p),item['id'],[expected]) for p in (d/'resumed').glob('*-thread_items_list.json'))
 assert any(find_item(e,item['id'],[expected]) for p in (d/'saved-sessions').rglob('*.jsonl') for e in rows(p))
 artifact=d/'provider'/('generated.png' if kind=='image' else 'generated.mp4');media=artifact.read_bytes()
 if kind=='image':assert media==base64.b64decode(response['data'][0]['b64_json'])
 else:
  assert response['id']==producer['job_id'] and response['status']=='completed'
  content=[v for v in captures if '/content?' in v['url']];assert len(content)==1 and content[0]['body_sha256']==sha(media)
  assert sha(base64.b64decode(posted['frame_images'][0]['image_url']['url'].split(',',1)[1]))==sha((root/'first-frame.png').read_bytes())
 subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(artifact),'-f','null','-'],check=True,capture_output=True)
 return {'case':case,'modality':kind,'transport':typ,'model':config['request']['model'],'tool_item_id':item['id'],'service_job_id':producer.get('job_id'),'usage':expected,'binary_sha256':expected_binary_sha,'generation_POSTs':1,'raw_HTTP_wire_event_history_restart_exact':True,'quantity_strings_unchanged':True,'artifact_sha256':sha(media),'no_response_replay':True}
def verify_native(root,expected_binary_sha):
 root=Path(root);d=root/'case';result=read(d/'result.json');plan=read(root/'plan.json')
 assert result['passed'] and result['native_generations']==1 and result['reloaded_history_matches']
 assert read(d/'live/binary.json')['sha256']==expected_binary_sha
 metas=list(d.glob('image-response-*.metadata.json'));assert len(metas)==1;meta=read(metas[0])
 assert meta['status']==200 and plan['marker'] in meta['request_prompt']
 body=d/metas[0].name.replace('.metadata.json','.body.json');raw=d/metas[0].name.replace('.metadata.json','.raw.bin')
 assert sha(body.read_bytes())==meta['decoded_sha256'] and sha(raw.read_bytes())==meta['raw_sha256']
 response=read(body);assert 'usage' in response
 events=rows(d/'live/events.jsonl');items=[e['params']['item'] for e in events if e.get('method')=='item/completed' and e.get('params',{}).get('item',{}).get('type')=='imageGeneration'];assert len(items)==1;item=items[0]
 assert 'usage' in item and exact(item['usage'],response['usage']) and exact(meta['usage'],response['usage'])
 assert response['data'][0]['generation_id']==item['generationId']
 calls=[e['params']['item'] for e in events if e.get('method')=='rawResponseItem/completed' and e.get('params',{}).get('item',{}).get('type')=='custom_tool_call' and 'tools.image_gen__imagegen(' in e['params']['item'].get('input','')];assert len(calls)==1 and calls[0]['input'].count('tools.image_gen__imagegen(')==1
 outputs=rows(d/'actual-tool-outputs.jsonl');prefix='LIVE_RESULT_'+plan['marker']+'='
 matched=[e['item'] for e in outputs if e['item']['call_id']==calls[0]['call_id']];assert len(matched)==1
 text=next(v['text'] for v in matched[0]['output'] if v.get('type')=='input_text' and v.get('text','').startswith(prefix));assert exact(json.loads(text[len(prefix):])['usage'],response['usage'])
 image=base64.b64decode(response['data'][0]['b64_json']);assert image==(d/'generated.png').read_bytes()
 actual=next(v['image_url'] for v in matched[0]['output'] if v.get('type')=='input_image');assert base64.b64decode(actual.split(',',1)[1])==image
 assert item['status']=='completed'
 assert meta['request_timestamp']<meta['response_timestamp']
 assert any(find_item(read(p),item['id'],response['usage']) for p in (d/'resumed').glob('*-thread_items_list.json'))
 assert any(find_item(e,item['id'],response['usage']) for p in (d/'saved-sessions').rglob('*.jsonl') for e in rows(p))
 return {'case':'native-imagegen','modality':'native-imagegen','transport':'imageGeneration','tool_item_id':item['id'],'usage':response['usage'],'binary_sha256':expected_binary_sha,'generation_POSTs':1,'raw_HTTP_wire_event_history_restart_exact':True,'artifact_sha256':sha(image),'no_response_replay':True}
