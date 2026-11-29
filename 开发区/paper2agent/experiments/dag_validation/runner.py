"""D08 v1.0.0: local control-flow fixtures and honest real-task preflight.
No model calls, archive execution or claimed scientific reproduction.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time
import uuid

VERSION = '1.0.0'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()


def ref(path):
    data = path.read_bytes()
    return dict(artifact_id=path.name, uri=path.resolve().as_uri(), sha256=digest(data), size_bytes=len(data), media_type='application/json')


def resolve_gap(gap):
    """Only supplied evidence or validation observations may resolve a gap."""
    if gap.get('material_evidence'):
        return {'decision': 'material', 'evidence': gap['material_evidence'], 'assumption': gap.get('answer')}
    candidates = gap.get('validation_candidates', [])
    if candidates:
        if gap.get('split') != 'validation' or gap.get('direction') not in ('min', 'max'):
            raise ValueError('hypothesis decisions require validation split and frozen direction')
        if len(candidates) > gap.get('max_candidates', 0):
            raise ValueError('hypothesis budget exhausted')
        if any(not math.isfinite(c['score']) for c in candidates):
            raise ValueError('nonfinite validation score')
        pick = min if gap['direction'] == 'min' else max
        return {'decision': 'validation', 'selected': pick(candidates, key=lambda c: c['score']), 'assumption': True}
    return {'decision': 'needs_input', 'question': gap.get('question', 'Supply missing experimental specification')}


def score_fixture(directory):
    """Independent re-reading and integrity checks; synthetic targets only."""
    directory = Path(directory)
    lock = json.loads((directory / 'candidate_lock.json').read_text())
    for name in ('predictions.json', 'fixture_targets.json', 'frozen_config.json'):
        if digest((directory / name).read_bytes()) != lock['hashes'][name]:
            raise ValueError('candidate artifact changed: ' + name)
    pred = json.loads((directory / 'predictions.json').read_text())
    truth = json.loads((directory / 'fixture_targets.json').read_text())
    if pred['ids'] != truth['ids'] or not pred['ids'] or len(set(pred['ids'])) != len(pred['ids']):
        raise ValueError('sample IDs mismatch or duplicates')
    if len(pred['values']) != len(truth['values']) or len(pred['values']) != len(pred['ids']):
        raise ValueError('prediction shape mismatch')
    if not all(math.isfinite(x) for x in pred['values'] + truth['values']):
        raise ValueError('nonfinite metric input')
    return sum((a-b)**2 for a, b in zip(pred['values'], truth['values'])) / len(pred['values'])


def run(config, condition, seed, budget, output, mode='fixture'):
    if condition not in ('A', 'B') or not math.isfinite(budget) or budget <= 0:
        raise ValueError('invalid condition or time budget')
    if mode not in ('fixture', 'preflight') or config.get('kind') != mode:
        raise ValueError('config provenance does not match execution mode')
    retries = config.get('max_repairs', 0)
    if not isinstance(retries, int) or retries < 0 or retries > 10:
        raise ValueError('max_repairs must be an integer in 0..10')
    run_id = config['task_key'] + '-' + condition + '-' + uuid.uuid4().hex[:12]
    # Never use task keys to traverse outside the requested output root.
    if '/' in run_id or '\\' in run_id or '..' in run_id:
        raise ValueError('invalid task key')
    directory = Path(output) / run_id
    directory.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    events, nodes = [], []
    frozen = dict(config=config, condition=condition, seed=seed, budget_seconds=budget,
                  model=None, prompt_version=None, model_calls=0, mode=mode)
    (directory / 'frozen_config.json').write_bytes(encoded(frozen))
    def put(name, value):
        path = directory / name
        path.write_bytes(encoded(value))
        return ref(path)
    def event(stage, status, name, refs=(), error=None):
        item = dict(schema_version=VERSION, task_id=config['task_key'], revision=1,
                    event_id=len(events)+1, stage=stage, status=status,
                    timestamp=datetime.now(timezone.utc).isoformat(), attempt_id=name,
                    message=name, error_code=error, artifact_refs=list(refs))
        events.append(item)
        with (directory / 'events.jsonl').open('a') as stream:
            stream.write(json.dumps(item) + '\n')
    def step(stage, name, payload, failed=False):
        if time.monotonic()-start >= budget:
            raise TimeoutError('wall_clock_budget_exhausted')
        event(stage, 'running', name, [ref(directory/'frozen_config.json')])
        artifact = put(name+'.json', payload)
        nodes.append({'id': name, 'predecessor': nodes[-1]['id'] if nodes else None,
                      'revision': 1, 'input_refs': [ref(directory/'frozen_config.json')], 'output_refs': [artifact]})
        event(stage, 'failed' if failed else 'succeeded', name, [artifact], payload.get('reason') if failed else None)
    state, reasons, metric, repairs = 'failed', [], None, 0
    try:
        if mode == 'preflight':
            reasons = config.get('blockers', []) + ['paper_reproduction_adapter_not_implemented']
            step('intake', 'preflight', {'blockers': reasons})
            state = 'needs_input'
        else:
            gap = resolve_gap(config.get('gap', {'material_evidence': ['synthetic fixture specification']}))
            step('intake', 'gap_resolution', gap)
            missing = config.get('missing_spec', [])
            if condition == 'B' and (missing or gap['decision'] == 'needs_input'):
                reasons = ['critical_spec_missing']
                state = 'needs_input'
                step('intake', 'spec_gate', {'missing': missing, 'reason': reasons[0]}, True)
            else:
                step('intake', 'spec_gate', {'enabled': condition == 'B', 'gap': gap})
                failures = config.get('smoke_failures', 0)
                accepted = condition == 'A'
                if condition == 'B':
                    for attempt in range(retries+1):
                        passed = attempt >= failures
                        step('coding', f'smoke_{attempt}', {'passed': passed, 'reason': None if passed else 'fixture_smoke_failure', 'code_revision': attempt+1}, not passed)
                        if passed:
                            accepted = True
                            break
                        if attempt < retries:
                            repairs += 1
                            step('coding', f'repair_{repairs}', {'code_revision': repairs+1, 'fixture_only': True})
                if not accepted:
                    reasons = ['repair_budget_exhausted']
                elif config.get('training_failure'):
                    step('coding', 'train', {'reason': 'fixture_training_failure'}, True)
                    reasons = ['training_failed']
                else:
                    step('coding', 'train', {'fixture_only': True, 'seed': seed})
                    step('coding', 'validation', {'split': 'validation', 'fixture_only': True})
                    put('predictions.json', {'ids': ['synthetic-0', 'synthetic-1'], 'values': [1., 3.]})
                    put('fixture_targets.json', {'ids': ['synthetic-0', 'synthetic-1'], 'values': [1., 2.]})
                    step('coding', 'candidate_lock', {'hashes': {n: digest((directory/n).read_bytes()) for n in ('predictions.json', 'fixture_targets.json', 'frozen_config.json')}, 'protocol': 'synthetic-mse-v1'})
                    metric = score_fixture(directory)
                    step('evaluation', 'score', {'name': 'mse', 'value': metric, 'provenance': 'fixture'})
                    state = 'succeeded'
    except TimeoutError:
        state, reasons = 'failed', ['wall_clock_budget_exhausted']
    except (ValueError, KeyError, TypeError) as exc:
        state, reasons = 'failed', ['invalid_fixture: ' + str(exc)]
    result = dict(schema_version=VERSION, run_id=run_id, task_key=config['task_key'], condition=condition,
                  seed=seed, status=state, reason_codes=reasons, provenance=mode,
                  actual_experiment_attempt=False, full_execution=False, fixture_completed=state=='succeeded',
                  metric=metric, reference=None, performance_gap=None, gap_reason='no paper reference or real execution',
                  repairs=repairs, human_interventions=0, elapsed_seconds=time.monotonic()-start,
                  model_calls=0, model_cost=0, external_judge_cost=0, cost_currency='USD',
                  config_ref=ref(directory/'frozen_config.json'))
    put('result.json', result)
    put('dag.json', nodes)
    put('artifact_manifest.json', [ref(p) for p in sorted(directory.iterdir()) if p.is_file()])
    return directory, result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    parser.add_argument('--condition', choices=['A', 'B'], required=True)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--budget-seconds', type=float, default=30)
    parser.add_argument('--output', required=True)
    parser.add_argument('--mode', choices=['fixture', 'preflight'], default='fixture')
    args = parser.parse_args()
    path, result = run(json.loads(Path(args.config).read_text()), args.condition, args.seed, args.budget_seconds, args.output, args.mode)
    print(json.dumps({'directory': str(path), **result}, ensure_ascii=False))
    return 0 if result['status']=='succeeded' else 2

if __name__ == '__main__':
    raise SystemExit(main())
