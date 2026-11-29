"""Host-owned evaluator for the single synthetic D10 fixture, not paper scoring."""
import ast
import hashlib

from backend.runner.d10_sandbox import run_fixture


def evaluate_fixture(source, job_dir):
    # Restrict the accepted program for this canary to the expected tiny pure
    # addition function and its one display call.  This is not a general code
    # correctness or adversarial isolation proof.
    expected = ast.parse('def add(a, b):\n    return a + b\n\nprint(add(1, 1))\n')
    try:
        parsed = ast.parse(source)
        structure_ok = ast.dump(parsed, include_attributes=False) == ast.dump(expected, include_attributes=False)
    except SyntaxError:
        structure_ok = False
    result = {'version': '1.0.0', 'kind': 'synthetic_fixture_evaluator',
              'candidate_sha256': hashlib.sha256(source.encode()).hexdigest(),
              'structure_ok': structure_ok, 'passed': False,
              'limitation': 'fixed synthetic fixture only; not paper or adversarial evaluation'}
    if not structure_ok:
        result['reason'] = 'fixture_structure_mismatch'
        return result
    # Host-owned checks execute independently from the original job. Neither
    # hidden benchmark labels nor evaluation data are exposed to the driver.
    probe = source + '\nprint(add(0, 0))\nprint(add(-2, 3))\nprint(add(7, -4))\n'
    feedback = run_fixture(probe, job_dir)
    result['job_status'] = feedback['status']
    result['exit_code'] = feedback['exit_code']
    result['observed_stdout'] = feedback['stdout']
    result['expected_stdout'] = '2\n0\n1\n3\n'
    result['passed'] = feedback['status'] == 'succeeded' and feedback['stdout'] == result['expected_stdout']
    return result
