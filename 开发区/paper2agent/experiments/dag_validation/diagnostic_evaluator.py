"""Separate process for the diagnostic holdout; no official paper scoring."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def evaluate(run):
    run=Path(run)
    lock=json.loads((run/'candidate_lock.json').read_text())
    prediction_lock=json.loads((run/'prediction_lock.json').read_text())
    if prediction_lock['candidate_lock_sha256'] != sha(run/'candidate_lock.json'):
        raise ValueError('candidate lock mismatch')
    for relative, checksum in {**lock['hashes'], **prediction_lock['hashes']}.items():
        if Path(relative).is_absolute() or '..' in Path(relative).parts:
            raise ValueError('invalid locked path')
        if sha(run/relative) != checksum:
            raise ValueError('locked artifact changed: '+relative)
    frozen=json.loads((run/'frozen_config.json').read_text())
    if frozen['protocol'] != 'diagnostic-ridge-next-step-v1' or frozen['official_paper_evaluation']:
        raise ValueError('unsupported scoring protocol')
    with np.load(run/'predictions.npz',allow_pickle=False) as output, np.load(run/'evaluator/holdout.npz',allow_pickle=False) as truth:
        pred, actual = output['predictions'], truth['targets']
        if not np.array_equal(output['ids'],truth['ids']) or len(np.unique(output['ids'])) != len(output['ids']):
            raise ValueError('sample identity mismatch')
        if pred.shape != actual.shape or pred.size == 0 or not np.isfinite(pred).all() or not np.isfinite(actual).all():
            raise ValueError('invalid prediction shape or values')
        # Deliberately independent reduction from the worker's validation expression.
        error=pred.astype(np.float64)-actual.astype(np.float64)
        mse=float(np.sum(np.square(error),dtype=np.float64)/error.size)
        mae=float(np.sum(np.abs(error),dtype=np.float64)/error.size)
    return {'mse':mse,'mae':mae,'sample_count':len(pred),'element_count':int(pred.size),
            'provenance':'real_training_data_diagnostic','official_paper_evaluation':False,
            'candidate_lock_sha256':sha(run/'candidate_lock.json'),
            'prediction_lock_sha256':sha(run/'prediction_lock.json')}

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('run')
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    result=evaluate(args.run)
    Path(args.output).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))
