"""Trusted CPU diagnostic baseline, NOT TimeVAE or an agent-generated model."""
import argparse
import json
from pathlib import Path
import numpy as np


def design(data):
    if data.ndim != 3 or min(data.shape) < 1 or data.shape[1] < 2 or not np.isfinite(data).all():
        raise ValueError('invalid finite [sample,time,feature] tensor')
    x = data[:, :-1, :].reshape(-1, data.shape[-1])
    return np.column_stack([x, np.ones(len(x))]), data[:, 1:, -1].reshape(-1)


def train(inputs, output, smoke=False):
    with np.load(inputs, allow_pickle=False) as data:
        train, val = data['train'], data['validation']
    if smoke:
        train, val = train[:16], val[:8]
    x, y = design(train)
    vx, vy = design(val)
    candidates = []
    weights = []
    for alpha in (1e-6, 1e-3, .1):
        penalty = np.eye(x.shape[1]) * alpha
        penalty[-1, -1] = 0
        w = np.linalg.solve(x.T @ x + penalty, x.T @ y)
        value = float(np.mean((vx @ w - vy)**2))
        if not np.isfinite(value):
            raise ValueError('invalid validation metric')
        weights.append(w)
        candidates.append({'alpha': alpha, 'validation_mse': value})
    best = min(range(len(candidates)), key=lambda i: candidates[i]['validation_mse'])
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    np.save(output/'weights.npy', weights[best], allow_pickle=False)
    (output/'selection.json').write_text(json.dumps({'method':'one_step_ridge_diagnostic', 'split':'validation', 'selected':best, 'candidates':candidates, 'smoke':smoke}, indent=2)+'\n')
    print(json.dumps({'smoke':smoke, 'train_rows':len(x), 'validation_rows':len(vx), 'selection':candidates[best]}))


def predict(inputs, weights, output):
    with np.load(inputs, allow_pickle=False) as data:
        features, ids = data['features'], data['ids']
    w = np.load(weights, allow_pickle=False)
    x = np.column_stack([features.reshape(-1, features.shape[-1]), np.ones(features.shape[0]*features.shape[1])])
    predictions = (x @ w).reshape(features.shape[:2])
    if not np.isfinite(predictions).all():
        raise ValueError('invalid predictions')
    np.savez(output, predictions=predictions, ids=ids)
    print(json.dumps({'predictions_shape':list(predictions.shape)}))

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('phase', choices=['smoke','train','predict'])
    parser.add_argument('--inputs', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--weights')
    args=parser.parse_args()
    if args.phase == 'predict': predict(args.inputs,args.weights,args.output)
    else: train(args.inputs,args.output,args.phase=='smoke')
