"""Opt-in, standalone paid synthetic canary, separate from the D10 mock UI.

Requires a fresh audit directory and explicit --execute-paid. It never resumes
or repeats a failed/interrupted run. API costs in the ledger are estimates;
actual billed amounts must be checked with the provider separately.
"""
from __future__ import annotations

import argparse
import ast
import difflib
import json
import time
from pathlib import Path

from backend.d10 import paid_provider as provider
from backend.d10.evaluator import evaluate_fixture
from backend.runner.d10_sandbox import run_fixture

INITIAL = 'def add(a, b):\n    return missing_total\n\nprint(add(1, 1))\n'


def run(root, key_loader, *, model='deepseek-v4-pro', transport=provider.https_transport,
        sandbox=run_fixture, evaluator=evaluate_fixture):
    root = Path(root)
    root.mkdir(mode=0o700, parents=False, exist_ok=False)
    status_path = root / 'run-status.json'
    status = {'version': '1.0.0', 'driver_source': 'deepseek_paid_api',
              'status': 'preflight', 'model_requested': model,
              'budget_yuan': '1', 'actual_cost_yuan': None,
              'started_at_unix': time.time(), 'purpose': 'fixed synthetic fixture'}
    provider._atomic(status_path, status)
    try:
        # Make sure real isolation is available before any model request.
        probe = sandbox("print('sandbox-ready')\n", root / 'sandbox-preflight')
        if (not probe.get('sandbox_started') or probe.get('status') != 'succeeded'
                or probe.get('stdout', '').strip() != 'sandbox-ready'):
            raise RuntimeError('sandbox preflight failed; no model request sent')
        (root / 'task-initial.py').write_text(INITIAL, encoding='utf-8')
        key = key_loader()
        if not isinstance(key, str) or not key:
            raise ValueError('credential unavailable')
        common = dict(model=model, key=key, input_yuan_per_million=9,
                      output_yuan_per_million=27, transport=transport)
        status['status'] = 'requesting_first_action'
        provider._atomic(status_path, status)
        first = provider.attempt(root / 'provider', phase=1, **common)
        if first != {'action': 'run'}:
            raise RuntimeError('invalid first action')
        status['status'] = 'executing_initial_fixture'
        provider._atomic(status_path, status)
        failure = sandbox(INITIAL, root / 'job-1')
        if (failure.get('status') != 'failed' or not failure.get('sandbox_started')
                or "NameError: name 'missing_total' is not defined" not in failure.get('stderr', '')):
            raise RuntimeError('expected synthetic NameError not observed')
        status['status'] = 'requesting_repair'
        provider._atomic(status_path, status)
        second = provider.attempt(root / 'provider', phase=2, **common)
        source = second['content']
        # The local bubblewrap runner is not a general untrusted-code sandbox.
        # Accept only the fixed pure addition fixture before executing model text.
        expected = ast.parse('def add(a, b):\n    return a + b\n\nprint(add(1, 1))\n')
        try:
            candidate = ast.parse(source)
        except SyntaxError:
            raise ValueError('invalid fixture source') from None
        if ast.dump(candidate, include_attributes=False) != ast.dump(expected, include_attributes=False):
            raise ValueError('fixture source outside fixed allowed structure')
        (root / 'task-repaired.py').write_text(source, encoding='utf-8')
        (root / 'repair.patch').write_text(''.join(difflib.unified_diff(
            INITIAL.splitlines(True), source.splitlines(True),
            fromfile='a/task.py', tofile='b/task.py')), encoding='utf-8')
        status['status'] = 'executing_repair'
        provider._atomic(status_path, status)
        feedback = sandbox(source, root / 'job-2')
        if feedback.get('status') != 'succeeded' or not feedback.get('sandbox_started'):
            raise RuntimeError('repaired fixture execution failed')
        independent = evaluator(source, root / 'independent-check')
        provider._atomic(root / 'evaluation.json', independent)
        if not independent.get('passed'):
            raise RuntimeError('independent synthetic fixture check failed')
        status.update(status='completed', finished_at_unix=time.time(),
                      limitation='fixed synthetic fixture only; not paper reproduction')
        provider._atomic(status_path, status)
        return status
    except BaseException as exc:
        status.update(status='blocked', error_type=type(exc).__name__,
                      finished_at_unix=time.time())
        provider._atomic(status_path, status)
        # Exception messages can contain sensitive SDK or transport information.
        raise RuntimeError('paid synthetic run blocked; inspect local audit; do not retry') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit-dir', required=True, help='new, persistent directory; must not exist')
    parser.add_argument('--key-file', required=True, help='user-owned 0600 file; secret never printed')
    parser.add_argument('--model', choices=['deepseek-v4-pro'], default='deepseek-v4-pro')
    parser.add_argument('--execute-paid', action='store_true', help='explicitly start billable requests')
    args = parser.parse_args()
    if not args.execute_paid:
        parser.error('--execute-paid required; no request sent')
    result = run(args.audit_dir, lambda: provider.read_key_file(args.key_file), model=args.model)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
