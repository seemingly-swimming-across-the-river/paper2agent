import json
import tempfile
import unittest
from runner import run
from report import summarize

class ReportTests(unittest.TestCase):
    def test_recompute_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory,_=run({'task_key':'fixture','kind':'fixture'},'B',7,30,tmp)
            report=summarize(tmp)
            self.assertEqual(report['actual_experiment_attempts'],0)
            self.assertEqual(len(report['runs']),1)
            result=json.loads((directory/'result.json').read_text())
            result['metric']=42
            (directory/'result.json').write_text(json.dumps(result))
            with self.assertRaises(ValueError): summarize(tmp)
