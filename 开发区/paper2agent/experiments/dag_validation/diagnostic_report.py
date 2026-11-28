"""Integrity-check every attempt and independently reduce diagnostic metrics."""
import argparse
import json
import math
from pathlib import Path
import numpy as np
from diagnostic_evaluator import evaluate, sha


def summarize(root):
    root=Path(root)
    plan=json.loads((root/'plan.json').read_text())
    results=[]
    paired={}
    for result_path in sorted((root/'runs').glob('*/result.json')):
        run=result_path.parent
        for path,checksum in json.loads((run/'artifact_manifest.json').read_text()).items():
            if Path(path).is_absolute() or '..' in Path(path).parts or sha(run/path)!=checksum:
                raise ValueError('manifest mismatch: '+path)
        result=json.loads(result_path.read_text())
        frozen=json.loads((run/'frozen_config.json').read_text())
        if frozen['data']['data_sha256']!=plan['data']['data_sha256'] or frozen['code_hashes']!=plan['source_hashes']:
            raise ValueError('plan source mismatch')
        if frozen['seed'] not in plan['seeds'] or frozen['condition'] not in plan['conditions'] or frozen['budget_seconds']!=plan['per_run_budget_seconds']:
            raise ValueError('plan configuration mismatch')
        if result['status']=='succeeded':
            verified=evaluate(run)
            if verified!=result['metric']:
                raise ValueError('stored evaluation mismatch')
            with np.load(run/'predictions.npz',allow_pickle=False) as pred, np.load(run/'evaluator/holdout.npz',allow_pickle=False) as truth:
                errors=[float(a)-float(b) for a,b in zip(pred['predictions'].flat,truth['targets'].flat)]
            mse=math.fsum(e*e for e in errors)/len(errors)
            mae=math.fsum(abs(e) for e in errors)/len(errors)
            if not math.isclose(mse,verified['mse'],rel_tol=1e-12) or not math.isclose(mae,verified['mae'],rel_tol=1e-12):
                raise ValueError('independent scalar metric mismatch')
            result['scalar_recomputed_metrics']={'mse':mse,'mae':mae}
        results.append(result)
        key=(result['seed'],result['condition'])
        if key in paired:
            raise ValueError('multiple attempts need explicit attempt-level aggregation')
        paired[key]=result
    comparisons=[]
    for seed in plan['seeds']:
        a,b=paired[(seed,'A')],paired[(seed,'B')]
        comparisons.append({'seed':seed,'both_completed':a['status']==b['status']=='succeeded',
                            'mse_equal':a['metric']['mse']==b['metric']['mse'] if a['metric'] and b['metric'] else None,
                            'B_minus_A_seconds':b['elapsed_seconds']-a['elapsed_seconds']})
    return {'plan_sha256':sha(root/'plan.json'),'run_count':len(results),'runs':results,'pairs':comparisons,
            'paper_reproductions':0,'claim':'engineering diagnostics only; no demonstrated scientific or execution-success improvement'}

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root')
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    result=summarize(args.root)
    Path(args.output).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'run_count':result['run_count'],'pairs':result['pairs']}))
