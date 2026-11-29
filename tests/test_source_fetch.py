"""Real local Git objects exercise transport, cache reuse and source identity.

Only the remote URL/protocol in the fixture are substituted; Git, archive
creation, source comparison, rejection paths and mode routing are real.
"""
from pathlib import Path
import io,json,os,subprocess,sys,tarfile,tempfile,unittest
from unittest.mock import patch,Mock
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import source_fetch as s
import engine as e

class Sources(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
  self.repo=self.root/'upstream';self.repo.mkdir()
  self.git('init','-q');self.git('config','user.name','fixture');self.git('config','user.email','fixture@invalid')
  (self.repo/'input').write_text('pinned upstream\n');(self.repo/'script').write_text('#!/bin/sh\n');(self.repo/'script').chmod(0o755)
  (self.repo/'link').symlink_to('input')
  self.git('add','.');self.git('commit','-qm','first');self.commit=self.git('rev-parse','HEAD')
  self.bundled=self.root/'source.tar.gz'
  with self.bundled.open('wb') as f:subprocess.run(['git','archive','--format=tar.gz',self.commit],cwd=self.repo,stdout=f,check=True)
  self.cache=self.root/'cache.git';self.remote=str(self.repo);self.calls=[]
  original=s.git_run
  def local(args,**kwargs):
   self.calls.append(args)
   # Test-only enable file transport; production git_run allows HTTPS only.
   return original(['-c','protocol.file.allow=always',*args],**kwargs)
  self.transport=patch.object(s,'git_run',side_effect=local);self.transport.start()
  self.url=patch.object(s,'OFFICIAL_REPOSITORY',self.remote);self.url.start()
 def tearDown(self):self.url.stop();self.transport.stop();self.tmp.cleanup()
 def git(self,*args):return subprocess.check_output(['git',*args],cwd=self.repo,stderr=subprocess.DEVNULL,text=True).strip()
 def acquire(self,name='fetched.tar',commit=None,bundled=None):return s.acquire('git',bundled or self.bundled,commit or self.commit,self.root/name,self.cache)
 def test_bundled_default_does_not_execute_git(self):
  p,r=s.acquire('bundled',self.bundled,self.commit,self.root/'unused')
  self.assertEqual(p,self.bundled);self.assertEqual(r['mode'],'bundled');self.assertEqual(self.calls,[])
 def test_clone_then_fetch_reuses_cache_and_ignores_branch_tip(self):
  first,r=self.acquire();self.assertEqual(r['cache_action'],'clone_and_fetch');self.assertTrue(r['matches_bundled_tree'])
  (self.repo/'input').write_text('new branch tip\n');self.git('commit','-qam','second')
  second,r=self.acquire('second.tar');self.assertEqual(r['cache_action'],'fetch')
  self.assertEqual(s.archive_identity(first),s.archive_identity(second));self.assertEqual(r['base_commit'],self.commit)
  self.assertEqual(sum('clone' in args for args in self.calls),1);self.assertEqual(sum('fetch' in args for args in self.calls),2)
 def test_different_tree_is_rejected_and_archive_removed(self):
  (self.repo/'input').write_text('other');self.git('commit','-qam','different')
  with self.assertRaises(s.SourceError) as ctx:self.acquire(commit=self.git('rev-parse','HEAD'))
  self.assertEqual(ctx.exception.code,'SOURCE_TREE_MISMATCH');self.assertFalse((self.root/'fetched.tar').exists())
 def test_mode_change_is_rejected(self):
  (self.repo/'script').chmod(0o644);self.git('add','script');self.git('commit','-qm','mode')
  with self.assertRaises(s.SourceError) as ctx:self.acquire(commit=self.git('rev-parse','HEAD'))
  self.assertEqual(ctx.exception.code,'SOURCE_TREE_MISMATCH')
 def test_wrong_remote_is_rejected_before_fetch(self):
  self.acquire();subprocess.run(['git','remote','set-url','origin','https://invalid.example/wrong.git'],cwd=self.cache,check=True)
  self.calls.clear()
  with self.assertRaises(s.SourceError) as ctx:self.acquire('other.tar')
  self.assertEqual(ctx.exception.code,'SOURCE_REMOTE_MISMATCH');self.assertFalse(any('fetch' in args for args in self.calls))
 def test_abandoned_clone_is_cleaned_before_reuse(self):
  abandoned=self.root/'.cache.git-work-interrupted';abandoned.mkdir();(abandoned/'partial').write_text('incomplete clone')
  self.acquire();self.assertFalse(abandoned.exists());self.assertTrue(self.cache.is_dir())
 def test_two_independent_callers_share_one_clone(self):
  import multiprocessing
  context=multiprocessing.get_context('fork');queue=context.Queue()
  def worker(name):
   try:
    _,receipt=self.acquire(name);queue.put(receipt['cache_action'])
   except Exception as ex:queue.put(type(ex).__name__+':'+str(ex))
  processes=[context.Process(target=worker,args=(str(i)+'.tar',)) for i in range(2)]
  for process in processes:process.start()
  for process in processes:process.join(20);self.assertEqual(process.exitcode,0)
  self.assertEqual(sorted(queue.get(timeout=5) for _ in processes),['clone_and_fetch','fetch'])
 def test_missing_commit_has_no_bundled_fallback(self):
  with self.assertRaises(s.SourceError):self.acquire(commit='f'*40)
  self.assertFalse((self.root/'fetched.tar').exists())
 def test_failed_clone_does_not_publish_cache(self):
  self.url.stop();self.url=patch.object(s,'OFFICIAL_REPOSITORY',str(self.root/'nonexistent'));self.url.start()
  with self.assertRaises(s.SourceError):self.acquire()
  self.assertFalse(self.cache.exists());self.assertEqual(list(self.root.glob('.*-work-*')),[])
 def test_symlink_cache_is_rejected(self):
  self.cache.symlink_to(self.repo,target_is_directory=True)
  with self.assertRaises(s.SourceError) as ctx:self.acquire()
  self.assertEqual(ctx.exception.code,'SOURCE_CACHE_INVALID')
 def test_commit_and_source_options_are_validated(self):
  for commit in ['HEAD','-bad','F'*40]:
   with self.assertRaises(s.SourceError):self.acquire(commit=commit)
  with self.assertRaises(s.SourceError):s.acquire('unknown',self.bundled,self.commit,self.root/'unused')
  with self.assertRaises(s.SourceError):s.acquire('bundled',self.bundled,self.commit,self.root/'unused',self.cache)
 def test_unsafe_and_duplicate_archive_paths_rejected(self):
  for names in [['../escape'],['same','same'],['/absolute']]:
   p=self.root/'bad.tar'
   with tarfile.open(p,'w') as t:
    for name in names:
     m=tarfile.TarInfo(name);m.size=1;t.addfile(m,io.BytesIO(b'x'))
   with self.assertRaises(s.SourceError):s.archive_identity(p)
 def test_timeout_is_bounded_and_suppresses_sensitive_stderr(self):
  process=Mock();process.pid=12345;process.communicate.side_effect=[subprocess.TimeoutExpired(['git'],300),(b'',None)]
  process.__enter__=Mock(return_value=process);process.__exit__=Mock(return_value=False)
  with patch.object(s.subprocess,'Popen',return_value=process),patch.object(s.os,'killpg') as kill:
   with self.assertRaises(s.SourceError) as ctx:s.git_run(['fetch'])
   kill.assert_called_once_with(12345,s.signal.SIGKILL)
  self.assertEqual(ctx.exception.code,'SOURCE_GIT_TIMEOUT')
 def test_build_routes_both_source_modes_and_offline_rejects_git_before_output(self):
  for mode in ['bundled','git']:
   out=self.root/mode
   with patch.object(e,'checked',side_effect=RuntimeError('stop after source selection')) as checked,patch.object(e.shutil,'disk_usage',return_value=Mock(free=20*1024**3)):
    with self.assertRaisesRegex(RuntimeError,'stop after source selection'):e.build(self.root/'adapter',out,source_mode=mode,git_cache=self.cache if mode=='git' else None)
    checked.assert_called_once_with(self.root/'adapter',out/'check',mode,self.cache if mode=='git' else None)
  out=self.root/'offline'
  with patch.object(e.shutil,'disk_usage',return_value=Mock(free=20*1024**3)):
   with self.assertRaises(e.Failure) as ctx:e.build(self.root/'adapter',out,offline=True,source_mode='git')
  self.assertEqual(ctx.exception.code,'SOURCE_OPTIONS_INVALID');self.assertFalse(out.exists())

if __name__=='__main__':unittest.main()
