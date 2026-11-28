"""Controller for bounded, real-data CPU diagnostics. Does not reproduce TimeVAE."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import time
import uuid
import numpy as np
from diagnostic_evaluator import evaluate, sha

HERE=Path(__file__).resolve().parent
PROTOCOL='diagnostic-ridge-next-step-v1'


def write(path, value):
    Path(path).write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')


def bounded(command, cwd, timeout, log):
    if timeout <= 0:
        raise TimeoutError('wall_clock_budget_exhausted')
    env={**os.environ, 'OPENBLAS_NUM_THREADS':'1', 'OMP_NUM_THREADS':'1', 'PYTHONHASHSEED':'0'}
    with Path(log).open('w') as stream:
        child=subprocess.Popen(command,cwd=cwd,stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=True)
        try:
            code=child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid,signal.SIGKILL)
            child.wait()
            raise TimeoutError('wall_clock_budget_exhausted')
    if code:
        raise RuntimeError('child_exit_'+str(code))


def audit(path):
    with np.load(path, allow_pickle=False) as stored:
        if stored.files != ['data']:
            raise ValueError('expected single data array')
        data=stored['data']
    if data.ndim != 3 or data.shape[0] < 30 or data.shape[1] < 2 or data.shape[2] < 1:
        raise ValueError('invalid sample/time/feature dimensions')
    if data.dtype.kind not in 'fi' or not np.isfinite(data).all():
        raise ValueError('expected finite numeric data')
    # Content hashes identify repeated complete sequences before partitioning.
    hashes=[hashlib.sha256(np.ascontiguousarray(sample).tobytes()).hexdigest() for sample in data]
    if len(set(hashes)) != len(hashes):
        raise ValueError('duplicate sample leakage risk; partition protocol requires revision')
    return data, {'shape':list(data.shape),'dtype':str(data.dtype),'finite':True,'duplicate_sequences':0,
                  'min':float(data.min()),'max':float(data.max()),'data_sha256':sha(path)}


def run(source, condition, seed, budget, output):
    if condition not in ('A','B') or not math.isfinite(budget) or not 0 < budget <= 300:
        raise ValueError('invalid diagnostic budget or condition')
    data, facts=audit(source)
    run_id=f'timevae-data-diagnostic-{condition}-s{seed}-'+uuid.uuid4().hex[:10]
    root=Path(output).resolve()/run_id
    root.mkdir(parents=True,exist_ok=False)
    start=time.monotonic()
    for name in ('code','inputs','evaluator','model','logs'):
        (root/name).mkdir()
    for name in ('diagnostic_worker.py','diagnostic_evaluator.py','diagnostic.py'):
        shutil.copyfile(HERE/name,root/'code'/name)
    rng=np.random.default_rng(seed)
    ids=rng.permutation(len(data))
    first,second=int(len(data)*.8),int(len(data)*.9)
    train_ids,val_ids,holdout_ids=ids[:first],ids[first:second],ids[second:]
    write(root/'split.json',{'train':train_ids.tolist(),'validation':val_ids.tolist(),'diagnostic_holdout':holdout_ids.tolist(),
                           'source':'training NPZ only; not official paper split'})
    np.savez(root/'inputs/train_validation.npz',train=data[train_ids],validation=data[val_ids])
    np.savez(root/'inputs/prediction_inputs.npz',features=data[holdout_ids,:-1,:],ids=holdout_ids)
    np.savez(root/'evaluator/holdout.npz',targets=data[holdout_ids,1:,-1],ids=holdout_ids)
    facts['split_counts']={'train':len(train_ids),'validation':len(val_ids),'diagnostic_holdout':len(holdout_ids)}
    write(root/'data_audit.json',facts)
    frozen={'protocol':PROTOCOL,'condition':condition,'seed':seed,'budget_seconds':budget,
            'official_paper_evaluation':False,'agent_generated':False,'model_calls':0,
            'model':'one-step ridge baseline, not TimeVAE','alpha_candidates':[1e-6,1e-3,.1],
            'metric':'MSE and MAE over every sample/time element of last feature; original scale',
            'selection':'minimum validation MSE; ordered alpha breaks ties','max_repairs':0,
            'python':platform.python_version(),'numpy':np.__version__,'python_executable':sys.executable,
            'data':facts,'split_sha256':sha(root/'split.json'),
            'code_hashes':{p.name:sha(p) for p in sorted((root/'code').iterdir())},
            'limitations':['trusted local processes, not OS-enforced isolation','diagnostic split from archived training data','no scientific reproduction claim']}
    write(root/'frozen_config.json',frozen)
    stages=[]
    def phase(name,args):
        item={'phase':name,'predecessor':stages[-1]['phase'] if stages else None,
              'started_at':datetime.now(timezone.utc).isoformat(),'command':args,
              'status':'running','log':str(root/'logs'/f'{name}.log')}
        stages.append(item)
        write(root/'steps.json',stages)
        try:
            bounded(args,root,budget-(time.monotonic()-start),item['log'])
            item['status']='succeeded'
        except Exception as exc:
            item['status']='failed'; item['reason']=str(exc)
            raise
        finally:
            item['ended_at']=datetime.now(timezone.utc).isoformat()
            write(root/'steps.json',stages)
    state,reason,metrics='failed',None,None
    try:
        worker=str(root/'code/diagnostic_worker.py')
        inputs=str(root/'inputs/train_validation.npz')
        if condition=='B':
            # Frozen semantic specification and applicable real numeric smoke checks.
            if frozen['protocol']!=PROTOCOL or frozen['metric']=='' or frozen['data']['duplicate_sequences']:
                raise ValueError('critical_spec_missing')
            phase('smoke',[sys.executable,worker,'smoke','--inputs',inputs,'--output',str(root/'smoke')])
        phase('train_validation',[sys.executable,worker,'train','--inputs',inputs,'--output',str(root/'model')])
        locked=['frozen_config.json','split.json','model/weights.npy','model/selection.json',
                'inputs/train_validation.npz','inputs/prediction_inputs.npz','evaluator/holdout.npz']
        locked+=['code/'+p.name for p in sorted((root/'code').iterdir())]
        write(root/'candidate_lock.json',{'locked_at':datetime.now(timezone.utc).isoformat(),'hashes':{p:sha(root/p) for p in locked}})
        phase('predict',[sys.executable,worker,'predict','--inputs',str(root/'inputs/prediction_inputs.npz'),
                         '--weights',str(root/'model/weights.npy'),'--output',str(root/'predictions.npz')])
        write(root/'prediction_lock.json',{'candidate_lock_sha256':sha(root/'candidate_lock.json'),'hashes':{'predictions.npz':sha(root/'predictions.npz')}})
        phase('evaluate',[sys.executable,str(root/'code/diagnostic_evaluator.py'),str(root),'--output',str(root/'evaluation.json')])
        metrics=json.loads((root/'evaluation.json').read_text())
        if metrics != evaluate(root):
            raise ValueError('independent_recompute_mismatch')
        state='succeeded'
    except (ValueError,RuntimeError,TimeoutError,OSError) as exc:
        reason=str(exc)
    result={'run_id':run_id,'condition':condition,'seed':seed,'status':state,'reason':reason,
            'provenance':'real_training_data_diagnostic','paper_reproduction':False,'official_paper_evaluation':False,
            'metric':metrics,'elapsed_seconds':time.monotonic()-start,'repairs':0,'human_interventions_during_run':0,
            'human_authored_diagnostic':True,'model_calls':0,'model_cost_usd':0,'external_judge_cost_usd':0,
            'performance_gap':None,'performance_gap_reason':'different method and diagnostic split; no valid paper reference',
            'config_sha256':sha(root/'frozen_config.json')}
    write(root/'result.json',result)
    write(root/'artifact_manifest.json',{str(p.relative_to(root)):sha(p) for p in sorted(root.rglob('*')) if p.is_file()})
    return root,result

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',required=True)
    parser.add_argument('--condition',choices=['A','B'],required=True)
    parser.add_argument('--seed',type=int,default=7)
    parser.add_argument('--budget-seconds',type=float,default=30)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    root,result=run(args.source,args.condition,args.seed,args.budget_seconds,args.output)
    print(json.dumps({'directory':str(root),**result}))
    raise SystemExit(0 if result['status']=='succeeded' else 2)
