"""Read-only scalar recomputation of a completed run, independent of engine code."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def flatten(value):
    if isinstance(value, dict):
        return sum((flatten(value[key]) for key in sorted(value)), [])
    if isinstance(value, list):
        return sum((flatten(item) for item in value), [])
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError('invalid numeric value')
    return [float(value)]


def recompute(root):
    root = Path(root)
    result = json.loads((root / 'evaluation.json').read_text())
    values = []
    for name, key in [('prediction.json', 'prediction_sha256'), ('truth-private.json', 'truth_sha256')]:
        obj = json.loads((root / name).read_text())
        raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
        expected=result.get(key) if key!='truth_sha256' else json.loads((root/'state.json').read_text())['truth_sha256']
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError('artifact hash changed')
        values.append(flatten(obj))
    prediction, truth = values
    if not truth or len(prediction) != len(truth):
        raise ValueError('invalid element counts')
    differences = [a - b for a, b in zip(prediction, truth)]
    mse = math.fsum(x * x for x in differences) / len(differences)
    mae = math.fsum(abs(x) for x in differences) / len(differences)
    if not math.isclose(mse, result['mse'], rel_tol=1e-12, abs_tol=1e-12) or not math.isclose(mae, result['mae'], rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError('independent recomputation differs')
    return {'run_id': result['run_id'], 'mse': mse, 'mae': mae, 'matches': True,
            'scope': 'scalar metric recomputation; not a replacement for structured contract checks'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    print(json.dumps(recompute(parser.parse_args().run)))
