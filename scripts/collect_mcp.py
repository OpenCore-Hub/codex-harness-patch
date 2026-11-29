#!/usr/bin/env python3
"""Run both immutable MCP catalogs against the exact current source build."""
from pathlib import Path
import argparse,json,os,shutil,subprocess,sys
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import engine as e
import production_gate as gate
import sdk_source_binding
from runtime.python_toolchain import python_tools
from runtime.acceptance_process import run as run_process
from runtime.acceptance_environment import with_loopback_bypass

def main():
 p=argparse.ArgumentParser();p.add_argument('--build',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--conformance-cli',type=Path,help='Existing official CLI from the pinned SDK workspace dependency');p.add_argument('--sdk-source',type=Path,help='Resolve the official CLI from this verified installed SDK workspace');a=p.parse_args()
 e.pins();build,meta,_=e.validate_build(a.build)
 if a.sdk_source is not None:
  if a.conformance_cli is not None:raise ValueError('Select sdk-source or conformance-cli, not both')
  sdk_source_binding.verify(a.sdk_source,sdk_source_binding.selected(e.read(build/'check/source-files.json')))
  program="const path=require('node:path');const pkg=require.resolve('@modelcontextprotocol/conformance/package.json',{paths:[process.argv[1]]});process.stdout.write(path.join(path.dirname(pkg),'dist/index.js'));"
  a.conformance_cli=Path(subprocess.check_output(['node','-e',program,str(a.sdk_source.resolve()/'sdk/typescript')],text=True).strip())
 if a.conformance_cli is not None and not a.conformance_cli.is_file():raise ValueError('Pinned official CLI file does not exist')
 out=e.fresh(a.out);source=build/'check/source/scripts/mcp_conformance';baselines=out/'mcp-baselines';baselines.mkdir()
 tools=python_tools(out/'tools');env=with_loopback_bypass(os.environ|{'PATH':str(tools)+os.pathsep+os.environ['PATH']})
 for name in ['regression-baseline-v1.json','review-regression-baseline-v1.json']:shutil.copyfile(source/name,baselines/name)
 for name,script,baseline,review in [('mcp-conformance','run_codex_compliance.py','regression-baseline-v1.json',False),('mcp-review','review_regressions.py','review-regression-baseline-v1.json',True)]:
  command=[sys.executable,'-B',str(source/script),str(build/'bin/codex'),'--mode','all','--report',str(out/(name+'.json')),'--baseline-report',str(baselines/baseline),'--artifact-parent',str(out),'--keep-artifacts']
  if not review:
   command+=['--transport','all']
   if a.conformance_cli is not None:command+=['--conformance-cli',str(a.conformance_cli.absolute())]
  with (out/(name+'.log')).open('xb') as log:code=run_process(command,cwd=source,env=env,log=log,timeout=900)
  if code:raise RuntimeError(name+' failed; no baseline or assertion changes are permitted')
  gate.verify_mcp_matrix(gate.read(out/(name+'.json')),gate.read(baselines/baseline),review=review)
 e.write(out/'collection-result.json',{'passed':True,'binary_sha256':meta['binary_sha256'],'media_generations':0,'baseline_files_modified':False})
if __name__=='__main__':main()
