"""Audit full Traffic source as host-only material; print no test values."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import numpy as np


def audit(path,lookback=96,horizon=96):
    path=Path(path); rows=0; first=None; previous=None; gaps=0
    with path.open(newline='') as stream:
        reader=csv.reader(stream);header=next(reader)
        if not header or header[0]!='date' or len(set(header))!=len(header):
            raise ValueError('invalid or duplicate columns')
        for row in reader:
            if len(row)!=len(header):raise ValueError('row width mismatch')
            timestamp=datetime.fromisoformat(row[0])
            if previous is not None:
                delta=(timestamp-previous).total_seconds()
                if delta<=0:raise ValueError('timestamps not strictly increasing')
                if delta!=3600:gaps+=1
            values=np.asarray(row[1:],dtype=np.float64)
            if not np.isfinite(values).all():raise ValueError('nonfinite data')
            if first is None:first=timestamp
            previous=timestamp;rows+=1
    if rows<lookback+horizon or len(header)-1!=862:raise ValueError('unexpected Traffic dimensions')
    train=int(rows*.7);test=int(rows*.2);validation=rows-train-test
    boundaries={'train':[0,train],'validation':[train-lookback,rows-test],'test':[rows-test-lookback,rows]}
    windows={key:end-start-lookback-horizon+1 for key,(start,end) in boundaries.items()}
    if min(windows.values())<=0:raise ValueError('split cannot support complete forecast windows')
    input_only={key:end-start-lookback+1 for key,(start,end) in boundaries.items()}
    return {'data_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'bytes':path.stat().st_size,
            'rows':rows,'variates':len(header)-1,'finite':True,'hourly_gap_count':gaps,
            'first_timestamp':first.isoformat(),'last_timestamp':previous.isoformat(),
            'raw_partition_rows':{'train':train,'validation':validation,'test':test},
            'lookback':lookback,'horizon':horizon,'source_slice_ranges_half_open':boundaries,
            'prediction_window_counts':windows,'lookback_only_window_counts':input_only,
            'paper_table4_equals_lookback_only_windows':input_only=={'train':12185,'validation':1757,'test':3509},
            'target_ranges_half_open':{'train':[lookback,train],'validation':[train,rows-test],'test':[rows-test,rows]},
            'paper_table4_counts':{'train':12185,'validation':1757,'test':3509},
            'paper_table4_equals_raw_partition':{'train':train,'validation':validation,'test':test}=={'train':12185,'validation':1757,'test':3509},
            'paper_table4_equals_prediction_windows':windows=={'train':12185,'validation':1757,'test':3509},
            'protocol_status':'draft_pending_resolution; no predictions or scores computed'}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('data');parser.add_argument('--output',required=True);args=parser.parse_args()
    result=audit(args.data);Path(args.output).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
