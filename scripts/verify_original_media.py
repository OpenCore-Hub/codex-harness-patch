from pathlib import Path
import hashlib,json,subprocess,sys
import argparse
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);a=p.parse_args();base=a.out.resolve()
if sys.flags.optimize:raise SystemExit('Python optimization is forbidden')
for name in ['gpt-image','ai-creator-talking-head-video']:
 out=base/name
 if name=='gpt-image':media=out/'generated.png'
 else:
  projects=list((out/'projects').iterdir());assert len(projects)==1
  clips=list((projects[0]/'clips').glob('*.mp4'));assert len(clips)==1;media=clips[0]
 probe=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type,codec_name,width,height','-of','json',str(media)],capture_output=True,text=True,check=True)
 info=json.loads(probe.stdout);assert any(v['codec_type']=='video' and v.get('width',0)>0 and v.get('height',0)>0 for v in info['streams'])
 decoded=subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(media),'-f','null','-'],capture_output=True,check=True)
 result={'passed':True,'artifact':str(media.relative_to(out)),'artifact_sha256':hashlib.file_digest(media.open('rb'),'sha256').hexdigest(),'decode_exit_code':decoded.returncode,'media':info}
 (out/'media-verification.json').write_text(json.dumps(result,indent=2)+'\n')
print('Both original Skill artifacts fully decoded')
