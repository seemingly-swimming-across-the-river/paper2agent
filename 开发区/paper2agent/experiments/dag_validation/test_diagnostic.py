import json
from pathlib import Path
import tempfile
import os
import sys
import unittest
import numpy as np
from diagnostic import audit, run, bounded
from diagnostic_evaluator import evaluate, sha

class NumericDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/'data.npz'
        np.savez(self.source,data=np.random.default_rng(1).normal(size=(60,5,3)))

    def test_pair_same_result_and_no_holdout_target_in_worker_inputs(self):
        a,ra=run(self.source,'A',7,30,self.root)
        b,rb=run(self.source,'B',7,30,self.root)
        self.assertEqual(ra['status'],'succeeded')
        self.assertEqual(rb['status'],'succeeded')
        self.assertEqual(ra['metric']['mse'],rb['metric']['mse'])
        self.assertEqual(ra['metric']['mae'],rb['metric']['mae'])
        self.assertFalse(ra['paper_reproduction'])
        with np.load(a/'inputs/prediction_inputs.npz',allow_pickle=False) as inputs:
            self.assertEqual(set(inputs.files),{'features','ids'})
        split=json.loads((a/'split.json').read_text())
        sets=[set(split[k]) for k in ['train','validation','diagnostic_holdout']]
        self.assertFalse(sets[0]&sets[1] or sets[0]&sets[2] or sets[1]&sets[2])
        events=json.loads((b/'steps.json').read_text())
        self.assertEqual([e['phase'] for e in events],['smoke','train_validation','predict','evaluate'])
        lock=json.loads((b/'candidate_lock.json').read_text())
        self.assertLess(lock['locked_at'],next(e['started_at'] for e in events if e['phase']=='evaluate'))
        self.assertEqual(evaluate(a),ra['metric'])
        # Corrupt a locked candidate; scoring must fail, even when predictions exist.
        with (a/'model/weights.npy').open('ab') as stream: stream.write(b'x')
        with self.assertRaisesRegex(ValueError,'locked artifact changed'): evaluate(a)

    def test_timeout_retains_failure_and_log(self):
        root,result=run(self.source,'B',7,.001,self.root)
        self.assertEqual(result['status'],'failed')
        self.assertEqual(result['reason'],'wall_clock_budget_exhausted')
        self.assertTrue((root/'result.json').exists())
        self.assertTrue((root/'artifact_manifest.json').exists())
        self.assertFalse((root/'evaluation.json').exists())

    def test_running_process_is_killed_at_deadline(self):
        log=self.root/'child.log'
        with self.assertRaises(TimeoutError):
            bounded([sys.executable,'-c','import os,time; print(os.getpid(),flush=True); time.sleep(60)'],self.root,.15,log)
        pid=int(log.read_text().strip())
        with self.assertRaises(ProcessLookupError): os.kill(pid,0)

    def test_invalid_data_and_duplicate_sequences_block(self):
        for data in [np.ones((60,5,3)),np.full((60,5,3),np.nan),np.ones((60,5))]:
            np.savez(self.source,data=data)
            with self.assertRaises(ValueError): audit(self.source)

if __name__=='__main__': unittest.main()
