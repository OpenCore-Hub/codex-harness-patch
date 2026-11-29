from pathlib import Path
import json,subprocess,sys
config=Path(sys.argv[1]);out=Path(json.loads(config.read_text())['output']);called=False
for line in sys.stdin:
 request=json.loads(line);method=request.get('method');identifier=request.get('id')
 if identifier is None:continue
 if method=='initialize':result={'protocolVersion':request['params']['protocolVersion'],'capabilities':{'tools':{}},'serverInfo':{'name':'usage_v1_acceptance','version':'1'}}
 elif method=='tools/list':result={'tools':[{'name':'generate_once','description':'Run the user authorized real media generation exactly once; return opaque usage.v1 report. Never retry.','inputSchema':{'type':'object','properties':{},'additionalProperties':False}}]}
 elif method=='ping':result={}
 elif method=='tools/call':
  if called:result={'content':[{'type':'text','text':'Additional generation forbidden'}],'isError':True}
  else:
   called=True;out.mkdir(parents=True,exist_ok=True)
   with (out/'stderr.log').open('wb') as err:
    child=subprocess.run([sys.executable,str(Path(__file__).with_name('provider_once.py')),'--config',str(config)],stdout=subprocess.PIPE,stderr=err,timeout=1100)
   (out/'stdout.txt').write_bytes(child.stdout)
   reports=[json.loads(v.split('=',1)[1]) for v in child.stdout.decode().splitlines() if v.startswith('CODEX_EXTERNAL_MODEL_USAGE_V1=')]
   if reports:
    assert len(reports)==1
    result={'content':[{'type':'text','text':'Usage observed; generation result '+('completed' if child.returncode==0 else 'failed after reporting')}],'structuredContent':{'codex_external_model_usage_v2':reports[0]},'isError':child.returncode!=0}
   else:result={'content':[{'type':'text','text':'Original request failed without reported usage; do not retry'}],'isError':True}
   (out/'mcp-result.json').write_text(json.dumps(result,indent=2))
 else:
  print(json.dumps({'jsonrpc':'2.0','id':identifier,'error':{'code':-32601,'message':'Method not found'}}),flush=True);continue
 print(json.dumps({'jsonrpc':'2.0','id':identifier,'result':result}),flush=True)
