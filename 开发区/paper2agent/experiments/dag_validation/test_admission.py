import copy
import json
from pathlib import Path
import tempfile
import unittest
from admission import REQUIRED,artifact,assess,export

class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.evidence=self.root/'evidence.json';self.evidence.write_text('{}')
        ref=artifact(self.evidence)
        self.spec={'task_id':'fixture-admission','revision':1,'frozen':True,'unresolved':[], 'paper':{'ref':ref},
                   'checks':{key:{'status':'passed','evidence_refs':[ref]} for key in REQUIRED}}

    def test_missing_check_does_not_admit(self):
        del self.spec['checks']['production_isolation']
        with self.assertRaisesRegex(ValueError,'missing mandatory'):assess(self.spec)

    def test_pass_requires_readable_immutable_evidence(self):
        self.spec['checks']['paper_target']['evidence_refs']=[]
        with self.assertRaises(ValueError):assess(self.spec)
        self.spec['checks']['paper_target']['evidence_refs']=[artifact(self.evidence)]
        self.evidence.write_text('tampered')
        with self.assertRaisesRegex(ValueError,'integrity'):assess(self.spec)

    def test_unresolved_or_unfrozen_never_admits(self):
        self.assertEqual(assess(self.spec)['status'],'admitted')
        self.assertEqual(assess(self.spec)['formal_runs_started'],0)
        self.spec['frozen']=False
        self.assertEqual(assess(self.spec)['status'],'needs_input')
        self.spec['frozen']=True;self.spec['unresolved']=['paper batch=32 vs official code batch=16']
        self.assertEqual(assess(self.spec)['status'],'needs_input')

    def test_canary_not_production_and_no_fabricated_metric(self):
        self.spec['checks']['production_isolation']={'status':'pending','reason':'only canary checked','release_condition':'verify framework/GPU mounts','evidence_refs':[]}
        path=self.root/'spec.json';path.write_text(json.dumps(self.spec))
        result=export(path,self.root/'out')
        self.assertEqual(result['status'],'needs_input');self.assertEqual(result['metrics'],[])
        view=json.loads((self.root/'out/task-view.json').read_text())
        self.assertEqual(view['stages'][1]['status'],'skipped')
        self.assertEqual(view['status'],'needs_input')

if __name__=='__main__':unittest.main()
