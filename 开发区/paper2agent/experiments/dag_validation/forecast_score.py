"""Host-only frozen forecast scorer; no training or reference-paper scores."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for part in iter(lambda:stream.read(1024*1024),b''):h.update(part)
    return h.hexdigest()


def load(path):
    with np.load(path,allow_pickle=False) as data:
        if set(data.files)!={'values','sample_ids','channel_ids','scale_id'}:
            raise ValueError('unexpected artifact fields')
        result={key:data[key].copy() for key in data.files}
    values=result['values']
    if values.ndim!=3 or 0 in values.shape or values.dtype.kind not in 'fi':
        raise ValueError('values must be nonempty numeric [sample,horizon,channel]')
    if not np.isfinite(values).all():raise ValueError('nonfinite values')
    for key,size in [('sample_ids',values.shape[0]),('channel_ids',values.shape[2])]:
        ids=result[key]
        if ids.ndim!=1 or ids.dtype.kind!='U' or len(ids)!=size or len(set(ids.tolist()))!=size or any(not x for x in ids):
            raise ValueError('invalid or duplicate '+key)
    if result['scale_id'].ndim!=0 or result['scale_id'].dtype.kind!='U':raise ValueError('invalid scale_id')
    return result


def score(prediction,truth,protocol,lock):
    if protocol.get('version')!='1.0.0' or protocol.get('reduction')!='mean_all_samples_horizons_channels':
        raise ValueError('unsupported scoring protocol')
    if lock.get('prediction_sha256')!=digest(prediction) or lock.get('truth_sha256')!=digest(truth):
        raise ValueError('artifact differs from host lock')
    ph=hashlib.sha256(json.dumps(protocol,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if lock.get('protocol_sha256')!=ph:raise ValueError('protocol differs from host lock')
    p=load(prediction);t=load(truth)
    if p['values'].shape!=t['values'].shape:raise ValueError('shape mismatch')
    for data in [p,t]:
        if data['values'].shape[1]!=protocol['horizon']:raise ValueError('horizon mismatch')
        if data['channel_ids'].tolist()!=protocol['channel_ids']:raise ValueError('channel order mismatch')
        if data['scale_id'].item()!=protocol['scale_id']:raise ValueError('scale mismatch')
        if set(data['sample_ids'].tolist())!=set(protocol['sample_ids']):raise ValueError('sample coverage mismatch')
    if len(set(protocol['sample_ids']))!=len(protocol['sample_ids']):raise ValueError('duplicate protocol IDs')
    # Reorder both arrays to the frozen manifest, never infer alignment from shape.
    def order(data):
        index={key:i for i,key in enumerate(data['sample_ids'].tolist())}
        return np.asarray([index[key] for key in protocol['sample_ids']],dtype=np.int64)
    pi,ti=order(p),order(t)
    squared=absolute=0.0;count=0
    # Float64 accumulation, bounded per-batch temporary; overlap is scored per window.
    with np.errstate(over='raise',invalid='raise'):
        for start in range(0,len(pi),64):
            delta=p['values'][pi[start:start+64]].astype(np.float64)-t['values'][ti[start:start+64]].astype(np.float64)
            squared+=float(np.sum(delta*delta,dtype=np.float64));absolute+=float(np.sum(np.abs(delta),dtype=np.float64));count+=delta.size
    if not np.isfinite([squared,absolute]).all():raise ValueError('metric overflow')
    return {'version':'1.0.0','evidence_kind':protocol['evidence_kind'],'mse':squared/count,'mae':absolute/count,
            'elements':count,'samples':len(pi),'horizon':protocol['horizon'],'channels':len(protocol['channel_ids']),
            'reduction':protocol['reduction'],'scale_id':protocol['scale_id'],'protocol_sha256':ph,
            'prediction_sha256':lock['prediction_sha256'],'truth_sha256':lock['truth_sha256'],
            'paper_reproduction':False,'note':'metric computation alone does not establish paper reproduction'}

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('prediction','truth','protocol','lock','output'):p.add_argument('--'+key,required=True)
    a=p.parse_args();result=score(a.prediction,a.truth,json.loads(Path(a.protocol).read_text()),json.loads(Path(a.lock).read_text()))
    with Path(a.output).open('x') as stream:json.dump(result,stream,indent=2)
    print(json.dumps(result))
