#!/usr/bin/env python3
"""Collect a complete qualification for one build; media spend is explicit.

No phase is resumed or replayed. A failed paid phase stops the sequence.
Promotion and installation remain separate operations after independent review.
"""
from pathlib import Path
import argparse,json,shutil,subprocess,sys,time
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import engine as e
import production_gate as gate

def main():
 p=argparse.ArgumentParser(description=__doc__)
 for name in ['build','target-dir','sdk-source','out']:p.add_argument('--'+name,type=Path,required=True)
 p.add_argument('--authorize-seven-generations',action='store_true');p.add_argument('--credential-file',type=Path);p.add_argument('--image-python',type=Path);p.add_argument('--login-home',type=Path,default=Path.home()/'.codex');p.add_argument('--confdir',type=Path,default=Path.home()/'.mitmproxy');p.add_argument('--upstream-proxy');a=p.parse_args()
 e.pins();build,meta,_=e.validate_build(a.build)
 if a.authorize_seven_generations:
  if not a.credential_file or not a.credential_file.is_file() or not a.image_python or not a.image_python.is_file():raise ValueError('Private provider credential and existing original image interpreter required before paid acceptance')
  if not (a.login_home/'auth.json').is_file() or not (a.confdir/'mitmproxy-ca-cert.pem').is_file():raise ValueError('Existing Codex login and capture CA required')
 out=e.fresh(a.out);production=out/'production';logs=out/'logs';logs.mkdir();steps=[]
 def run(name,command):
  started=time.time()
  with (logs/(name+'.log')).open('xb') as log:r=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
  steps.append({'phase':name,'exit_code':r.returncode,'started_at':started,'completed_at':time.time()});e.write(out/'progress.json',{'qualified':False,'steps':steps,'binary_sha256':meta['binary_sha256']})
  if r.returncode:raise RuntimeError(name+' failed; stop without retry; see '+str(logs/(name+'.log')))
 py=[sys.executable,'-B'];script=lambda name:py+[str(ROOT/'scripts'/name)]
 try:
  command=script('collect_production.py')+['--build',str(build),'--target-dir',str(a.target_dir.resolve()),'--sdk-source',str(a.sdk_source.resolve()),'--out',str(production)]
  if a.authorize_seven_generations:command+=['--include-auth-model-call','--login-home',str(a.login_home.resolve())]
  run('local-qualification',command)
  baselines=production/'mcp-baselines';baselines.mkdir()
  for name in ['regression-baseline-v1.json','review-regression-baseline-v1.json']:shutil.copyfile(build/'check/source/scripts/mcp_conformance'/name,baselines/name)
  for pattern,baseline,review in [('codex-mcp-conformance-*.json','regression-baseline-v1.json',False),('codex-mcp-review-*.json','review-regression-baseline-v1.json',True)]:
   reports=list((production/'sdk').glob(pattern))
   if len(reports)!=1:raise ValueError('Full MCP report missing or ambiguous')
   gate.verify_mcp_matrix(gate.read(reports[0]),gate.read(baselines/baseline),review=review)
  if not a.authorize_seven_generations:
   e.write(out/'result.json',{'state':'local_proofs_collected_not_qualified','binary_sha256':meta['binary_sha256'],'media_generations':0,'missing_required_phases':['http-oauth-app','five-live-cases','original-skills'],'steps':steps});return
  live=py+[str(ROOT/'maintain.py'),'live','--build',str(build),'--out',str(out/'live'),'--credential-file',str(a.credential_file.resolve()),'--login-home',str(a.login_home.resolve()),'--mitmproxy-confdir',str(a.confdir.resolve())]
  original=script('collect_original_skills.py')+['--build',str(build),'--out',str(production/'original-skills'),'--credential-file',str(a.credential_file.resolve()),'--login-home',str(a.login_home.resolve()),'--image-python',str(a.image_python.expanduser().absolute()),'--confdir',str(a.confdir.resolve())]
  if a.upstream_proxy:live+=['--upstream-proxy',a.upstream_proxy];original+=['--upstream-proxy',a.upstream_proxy]
  run('five-live-cases',live);run('two-original-skills',original)
  run('original-media-decode',script('verify_original_media.py')+['--out',str(production/'original-skills')])
  run('seal-production',py+[str(ROOT/'maintain.py'),'seal-production','--build',str(build),'--evidence',str(production)])
  e.write(out/'result.json',{'state':'qualified_pending_independent_release_review','binary_sha256':meta['binary_sha256'],'media_generations':7,'steps':steps,'default_install_changed':False})
 except BaseException as ex:
  e.write(out/'result.json',{'state':'failed_not_qualified','failure':str(ex),'steps':steps,'default_install_changed':False});raise
if __name__=='__main__':main()
