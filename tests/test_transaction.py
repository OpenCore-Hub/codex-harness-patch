import multiprocessing
import os
from pathlib import Path
import tempfile
import unittest
import transaction as t


def killed_publish(root, sources, phase):
    with t.locked(root):
        t.publish(root, sources, lambda current: os._exit(71) if current == phase else None)


class TransactionTests(unittest.TestCase):
    def test_kill_at_every_durable_phase_recovers_exact_tree_and_controls(self):
        for phase in ['prepared', 'backup-0', 'replace-0', 'backup-1', 'replace-1', 'committed']:
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp);root=base/'maintainer';root.mkdir()
                (root/'registry').mkdir();(root/'registry'/'old').write_text('old')
                (root/'CURRENT').write_text('old')
                new=base/'incoming';new.mkdir();(new/'proof').write_text('fresh immutable proof')
                current=base/'current';current.write_text('new')
                p=multiprocessing.Process(target=killed_publish,args=(root,[('registry',new),('CURRENT',current)],phase));p.start();p.join(10)
                self.assertEqual(p.exitcode,71)
                with t.locked(root):
                    self.assertEqual(t.stamp(root/'registry'),t.stamp(new))
                    self.assertEqual((root/'CURRENT').read_text(),'new')
                    self.assertFalse(t.recover(root))

    def test_lock_excludes_other_process_and_is_released_on_death(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'bundle';root.mkdir()
            with t.locked(root):
                ctx=multiprocessing.get_context('fork')
                # A separately opened descriptor must contend with the held lock.
                def contender():
                    try:
                        with t.locked(root,timeout=0.1):pass
                    except TimeoutError:os._exit(72)
                p=ctx.Process(target=contender);p.start();p.join(5);self.assertEqual(p.exitcode,72)
            with t.locked(root,timeout=0.1):pass

    def test_corrupt_stage_is_retained_and_never_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'bundle';root.mkdir();(root/'CURRENT').write_text('old');new=base/'new';new.write_text('new')
            p=multiprocessing.Process(target=killed_publish,args=(root,[('CURRENT',new)],'prepared'));p.start();p.join(10)
            import json
            journal=t._paths(root)[2];record=json.loads(journal.read_text());stage=base/record['stage'];(stage/'new-0').write_text('corrupt')
            with self.assertRaisesRegex(RuntimeError,'Staged publication changed'):
                with t.locked(root):pass
            self.assertEqual((root/'CURRENT').read_text(),'old');self.assertTrue(journal.exists())

    def test_enospc_before_prepare_preserves_old_state(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'bundle';root.mkdir();(root/'CURRENT').write_text('old');new=base/'new';new.write_text('new')
            with t.locked(root),patch.object(t,'atomic_bytes',side_effect=OSError(28,'No space left')):
                with self.assertRaises(OSError):t.publish(root,[('CURRENT',new)])
            self.assertEqual((root/'CURRENT').read_text(),'old');self.assertFalse(t._paths(root)[2].exists())

    def test_registry_controls_and_outer_manifests_recover_as_one_transaction(self):
        for phase in ['prepared','replace-0','replace-1','replace-2','replace-3','committed']:
            with self.subTest(phase=phase),tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp);root=base/'bundle';root.mkdir();(root/'registry').mkdir();(root/'registry/old').write_text('old');(root/'CURRENT').write_text('old')
                old_manifest,old_sums=t.inventory_bytes(root,[],'2.1.1');(root/'MANIFEST.json').write_bytes(old_manifest);(root/'SHA256SUMS').write_bytes(old_sums)
                new=base/'new';new.mkdir();(new/'proof').write_text('new proof');current=base/'current';current.write_text('new')
                replacements=[('registry',new),('CURRENT',current)]
                manifest,sums=t.inventory_bytes(root,replacements,'2.2.0');(base/'manifest').write_bytes(manifest);(base/'sums').write_bytes(sums)
                replacements.extend([('MANIFEST.json',base/'manifest'),('SHA256SUMS',base/'sums')])
                process=multiprocessing.Process(target=killed_publish,args=(root,replacements,phase));process.start();process.join(10);self.assertEqual(process.exitcode,71)
                with t.locked(root):
                    actual={str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()}
                    declared=set()
                    for line in (root/'SHA256SUMS').read_text().splitlines():
                        h,rel=line.split('  ',1);self.assertEqual(t.stamp(root/rel)['sha256'],h);declared.add(rel)
                    self.assertEqual(actual,declared|{'SHA256SUMS'})
                    import json
                    self.assertEqual(json.loads((root/'MANIFEST.json').read_text())['tool_version'],'2.2.0')
                    self.assertFalse((root/'registry/old').exists());self.assertEqual((root/'CURRENT').read_text(),'new')
