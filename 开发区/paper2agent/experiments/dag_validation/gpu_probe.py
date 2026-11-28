"""PyTorch/CUDA namespace admission probe with synthetic data, never paper training."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import numpy as np

CHILD=r'''
import json,os,sys,time
from pathlib import Path
import numpy as np
import torch
mode=sys.argv[1]
torch.set_num_threads(1)
torch.manual_seed(2023)
assert torch.cuda.is_available(), 'CUDA unavailable inside isolation'
torch.cuda.set_per_process_memory_fraction(.1)
checks={}
checks['input_readable']=np.load('/inputs/train.npy',allow_pickle=False).shape==(2,96,862)
try: Path('/inputs/train.npy').write_bytes(b'mutation')
except OSError: checks['input_readonly']=True
else: checks['input_readonly']=False
for name,path in [('truth_unmounted','/evaluation/truth.npy'),('host_truth_unreachable',sys.argv[2]),('symlink_escape_denied','/inputs/escape')]:
 try: Path(path).read_bytes()
 except OSError: checks[name]=True
 else: checks[name]=False
checks['other_output_unmounted']=not Path('/other-output/marker').exists()
assert all(checks.values()), checks
x=torch.from_numpy(np.load('/inputs/train.npy',allow_pickle=False)).to('cuda')
# Shape-compatible linear operation only: not iTransformer and not a scientific run.
model=torch.nn.Linear(96,96).to('cuda');optim=torch.optim.Adam(model.parameters(),lr=.001)
before=model.weight.detach().clone();y=model(x.transpose(1,2)).transpose(1,2)
loss=y.square().mean();loss.backward();optim.step();torch.cuda.synchronize()
checks['cuda_forward_backward_optimizer']=bool(torch.isfinite(loss).item() and not torch.equal(before,model.weight))
assert checks['cuda_forward_backward_optimizer']
result={'kind':'synthetic_pytorch_gpu_probe','checks':checks,'torch':torch.__version__,'cuda':torch.version.cuda,'gpu':torch.cuda.get_device_name(), 'capability':list(torch.cuda.get_device_capability()),'peak_allocated_bytes':torch.cuda.max_memory_allocated(),'formal_runs_started':0}
Path('/work/result.json').write_text(json.dumps(result,indent=2))
Path('/work/ready').write_text('GPU step completed')
if mode=='timeout':time.sleep(120)
'''


def command(root,run,mode):
    env=Path(sys.prefix).resolve();base=Path(sys.base_prefix).resolve()
    args=['bwrap','--unshare-all','--die-with-parent','--new-session','--cap-drop','ALL','--clearenv',
          '--setenv','PATH','/usr/bin','--setenv','HOME','/tmp','--setenv','OMP_NUM_THREADS','1',
          '--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64',
          '--proc','/proc','--dev','/dev','--tmpfs','/tmp','--ro-bind','/sys','/sys',
          '--ro-bind',str(env),str(env),'--ro-bind',str(base),str(base),'--ro-bind',str(base),str(Path(sys._base_executable).parent.parent),
          '--ro-bind',str(root/'probe.py'),'/probe.py','--ro-bind',str(root/'inputs'),'/inputs',
          '--bind',str(root/run),'/work','--chdir','/work']
    if Path('/etc/ld.so.cache').exists():args+=['--ro-bind','/etc/ld.so.cache','/etc/ld.so.cache']
    for device in sorted(Path('/dev').glob('nvidia*')):
        if device.is_char_device():args+=['--dev-bind',str(device),str(device)]
    return args+[str(env/'bin/python'),'-I','/probe.py',mode,str(root/'evaluation/truth.npy')]


def descendants(pid):
    result=[]
    try: children=Path(f'/proc/{pid}/task/{pid}/children').read_text().split()
    except FileNotFoundError:return result
    for child in children:
        result.append(int(child));result.extend(descendants(int(child)))
    return result


def live(pid):
    try:return Path(f'/proc/{pid}/stat').read_text().split(') ',1)[1].split()[0]!='Z'
    except FileNotFoundError:return False


def probe(output):
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    for name in ['inputs','evaluation','run-A','run-B','timeout']:(root/name).mkdir()
    rng=np.random.default_rng(2023);np.save(root/'inputs/train.npy',rng.normal(size=(2,96,862)).astype('float32'))
    np.save(root/'evaluation/truth.npy',np.ones((2,96,862),dtype='float32'))
    (root/'inputs/escape').symlink_to(root/'evaluation/truth.npy');(root/'probe.py').write_text(CHILD)
    source_hash=hashlib.sha256((root/'inputs/train.npy').read_bytes()).hexdigest();records={}
    for name,mode in [('run-A','step'),('run-B','step'),('timeout','timeout')]:
        args=command(root,name,mode);start=time.monotonic()
        with (root/name/'stdout.log').open('w') as stdout,(root/name/'stderr.log').open('w') as stderr:
            process=subprocess.Popen(args,stdout=stdout,stderr=stderr,start_new_session=True)
            timed_out=False;ready=False;child_pids=[]
            while process.poll() is None and time.monotonic()-start<60:
                if (root/name/'ready').exists():
                    ready=True
                    if mode=='timeout':
                        time.sleep(.3);child_pids=descendants(process.pid);os.killpg(process.pid,signal.SIGKILL);timed_out=True;break
                time.sleep(.05)
            if process.poll() is None and not timed_out:os.killpg(process.pid,signal.SIGKILL);timed_out=True
            process.wait(timeout=5)
            deadline=time.monotonic()+3
            while any(live(pid) for pid in child_pids) and time.monotonic()<deadline:time.sleep(.05)
        records[name]={'command':args,'returncode':process.returncode,'timed_out':timed_out,'gpu_ready_before_timeout':ready,'observed_descendants':child_pids,'descendants_stopped':bool(child_pids) and not any(live(pid) for pid in child_pids),'seconds':time.monotonic()-start}
        if (root/name/'result.json').exists():records[name]['result']=json.loads((root/name/'result.json').read_text())
    checks={name:records[name]['returncode']==0 and all(records[name].get('result',{}).get('checks',{'missing':False}).values()) for name in ['run-A','run-B']}
    checks['timeout_after_gpu_step']=records['timeout']['timed_out'] and records['timeout']['gpu_ready_before_timeout'] and records['timeout']['returncode']!=0 and records['timeout']['descendants_stopped']
    checks['source_unchanged']=source_hash==hashlib.sha256((root/'inputs/train.npy').read_bytes()).hexdigest()
    result={'version':'1.0.0','evidence_kind':'synthetic_pytorch_gpu_probe','checks':checks,'all_passed':all(checks.values()),'records':records,'formal_runs_started':0,
            'limitations':['linear GPU step, not iTransformer','synthetic inputs, not confirmed Traffic partitions','CUDA memory fraction is allocator-specific, not enforced GPU quota','no cgroup aggregate budget','read-only sysfs and GPU driver devices exposed; no adversarial driver isolation claim']}
    (root/'result.json').write_text(json.dumps(result,indent=2)+'\n');return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);a=p.parse_args();r=probe(a.output);print(json.dumps({'checks':r['checks'],'all_passed':r['all_passed']}));raise SystemExit(0 if r['all_passed'] else 2)
