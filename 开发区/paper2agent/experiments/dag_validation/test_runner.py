import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import runner

class Gates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def execute(self, condition='B', **changes):
        config = dict(task_key='synthetic', kind='fixture', max_repairs=1)
        config.update(changes)
        return runner.run(config, condition, 7, 30, self.tmp.name)

    def test_missing_spec_pauses_before_coding(self):
        path, result = self.execute(missing_spec=['metric'])
        self.assertEqual(result['status'], 'needs_input')
        self.assertFalse((path/'candidate_lock.json').exists())
        self.assertFalse(any(e['stage']=='coding' for e in map(json.loads, (path/'events.jsonl').read_text().splitlines())))

    def test_repair_and_exhaustion(self):
        _, repaired = self.execute(smoke_failures=1)
        path, exhausted = self.execute(smoke_failures=2)
        self.assertEqual(repaired['status'], 'succeeded')
        self.assertEqual(repaired['repairs'], 1)
        self.assertEqual(exhausted['reason_codes'], ['repair_budget_exhausted'])
        self.assertFalse((path/'candidate_lock.json').exists())

    def test_baseline_has_no_smoke_gate_but_locks(self):
        path, result = self.execute(condition='A', smoke_failures=2)
        self.assertTrue((path/'candidate_lock.json').exists())
        self.assertFalse((path/'smoke_0.json').exists())
        self.assertEqual(result['provenance'], 'fixture')
        self.assertFalse(result['actual_experiment_attempt'])

    def test_lock_precedes_score_and_recompute(self):
        path, result = self.execute()
        events = list(map(json.loads, (path/'events.jsonl').read_text().splitlines()))
        lock = next(e['event_id'] for e in events if e['attempt_id']=='candidate_lock' and e['status']=='succeeded')
        score = next(e['event_id'] for e in events if e['attempt_id']=='score')
        self.assertLess(lock, score)
        self.assertEqual(runner.score_fixture(path), result['metric'])
        self.assertEqual(result['metric'], .5)
        nodes = json.loads((path/'dag.json').read_text())
        seen = {None}
        for node in nodes:
            self.assertIn(node['predecessor'], seen)
            self.assertNotIn(node['id'], seen)
            seen.add(node['id'])

    def test_tamper_and_missing_lock_rejected(self):
        path, _ = self.execute()
        (path/'predictions.json').write_text('{}')
        with self.assertRaises(ValueError): runner.score_fixture(path)
        (path/'candidate_lock.json').unlink()
        with self.assertRaises(FileNotFoundError): runner.score_fixture(path)

    def test_domain_gap_routes_and_no_test_selection(self):
        self.assertEqual(runner.resolve_gap({'material_evidence':['page 3'], 'answer': 'train-only scaling'})['decision'], 'material')
        gap = dict(validation_candidates=[{'name':'x','score':2}, {'name':'y','score':1}], split='validation', direction='min', max_candidates=2)
        self.assertEqual(runner.resolve_gap(gap)['selected']['name'], 'y')
        self.assertEqual(runner.resolve_gap({})['decision'], 'needs_input')
        with self.assertRaises(ValueError): runner.resolve_gap(dict(gap, split='test'))
        with self.assertRaises(ValueError): runner.resolve_gap(dict(gap, max_candidates=1))

    def test_preflight_is_not_actual_attempt(self):
        path, result = runner.run(dict(task_key='candidate', kind='preflight', blockers=['missing_paper']), 'A', 7, 30, self.tmp.name, 'preflight')
        self.assertFalse(result['actual_experiment_attempt'])
        self.assertIsNone(result['metric'])
        self.assertEqual(result['status'], 'needs_input')
        with self.assertRaises(ValueError):
            runner.run(dict(task_key='x', kind='preflight'), 'A', 7, 30, self.tmp.name, 'fixture')

    def test_budget_preserves_partial_manifest(self):
        with patch('runner.time.monotonic', side_effect=[0,31,32]):
            path, result = self.execute()
        self.assertEqual(result['reason_codes'], ['wall_clock_budget_exhausted'])
        self.assertTrue((path/'artifact_manifest.json').exists())

    def test_invalid_budget_and_path(self):
        for budget in (0, -1, float('inf'), float('nan')):
            with self.assertRaises(ValueError): runner.run({'kind':'fixture'}, 'B', 7, budget, self.tmp.name)
        with self.assertRaises(ValueError): self.execute(task_key='../escape')

    def test_failure_retains_evidence(self):
        path, result = self.execute(training_failure=True)
        self.assertEqual(result['status'], 'failed')
        self.assertIsNone(result['metric'])
        self.assertTrue((path/'train.json').exists())

if __name__ == '__main__': unittest.main()
