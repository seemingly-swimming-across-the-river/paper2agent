"""D08 isolated canary checks. Never mounts actual benchmark evaluation truth."""
import argparse
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import time

CHILD = r'''
import json,os,sys
from pathlib import Path
mode=sys.argv[1]
if mode=='sleep':
 import time; time.sleep(60)
elif mode=='cpu':
 while True: pass
elif mode=='memory':
 try: block=bytearray(512*1024*1024)
 except MemoryError: print(json.dumps({'memory_cap_enforced':True}))
 else: raise SystemExit(9)
elif mode=='file':
 try: Path('/work/too-large').write_bytes(b'x'*(2*1024*1024))
 except OSError: print(json.dumps({'file_size_cap_enforced':True}))
 else: raise SystemExit(9)
elif mode=='evaluate':
 print(json.dumps({'evaluator_can_read':Path('/eval/canary').read_text()=='synthetic-private-canary'}))
else:
 checks={}
 checks['training_input_readable']=Path('/inputs/input').read_text()=='synthetic-public-input'
 try: Path('/inputs/input').write_text('mutation')
 except OSError: checks['training_input_readonly']=True
 else: checks['training_input_readonly']=False
 for name,path in [('evaluation_unmounted','/eval/canary'),('host_path_unreachable',sys.argv[2]),('symlink_escape_denied','/inputs/escape')]:
  try: Path(path).read_text()
  except OSError: checks[name]=True
  else: checks[name]=False
 checks['other_run_hidden']=not Path('/other-run/marker').exists()
 checks['network_namespace_loopback_only']=set(os.listdir('/sys/class/net'))<= {'lo'} if Path('/sys/class/net').exists() else None
 Path('/work/marker').write_text(sys.argv[3])
 checks['output_writable']=Path('/work/marker').read_text()==sys.argv[3]
 print(json.dumps(checks))
 if not all(v for k,v in checks.items() if k!='network_namespace_loopback_only'): raise SystemExit(7)
'''


def child_limits():
    resource.setrlimit(resource.RLIMIT_AS,(256*1024*1024,256*1024*1024))
    resource.setrlimit(resource.RLIMIT_CPU,(1,2))
    resource.setrlimit(resource.RLIMIT_FSIZE,(1024*1024,1024*1024))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))


def command(root, run_name, mode):
    root=Path(root).resolve()
    args=['bwrap','--unshare-all','--die-with-parent','--new-session','--cap-drop','ALL',
          '--clearenv','--setenv','PATH','/usr/bin','--setenv','LC_ALL','C',
          '--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64',
          '--proc','/proc','--dev','/dev','--tmpfs','/tmp',
          '--ro-bind',str(root/'probe.py'),'/probe.py',
          '--bind',str(root/run_name),'/work','--chdir','/work']
    if mode=='evaluate': args+=['--ro-bind',str(root/'evaluator'),'/eval']
    else: args+=['--ro-bind',str(root/'inputs'),'/inputs']
    return args+['/usr/bin/python3','-I','/probe.py',mode,str(root/'evaluator/canary'),run_name]


def execute(args, wall_seconds):
    start=time.monotonic()
    process=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                             start_new_session=True,preexec_fn=child_limits)
    timeout=False
    try: stdout,stderr=process.communicate(timeout=wall_seconds)
    except subprocess.TimeoutExpired:
        timeout=True
        os.killpg(process.pid,signal.SIGKILL)
        stdout,stderr=process.communicate()
    return {'command':args,'returncode':process.returncode,'wall_timeout':timeout,
            'stdout':stdout,'stderr':stderr,'seconds':time.monotonic()-start}


def probe(output):
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    for name in ('inputs','evaluator','run-A','run-B','budget'):(root/name).mkdir()
    (root/'probe.py').write_text(CHILD)
    (root/'inputs/input').write_text('synthetic-public-input')
    (root/'evaluator/canary').write_text('synthetic-private-canary')
    (root/'inputs/escape').symlink_to(root/'evaluator/canary')
    records={}
    for name,run_name,mode,seconds in [('train_A','run-A','train',5),('train_B','run-B','train',5),
                                      ('evaluation','budget','evaluate',5),('wall_budget','budget','sleep',.3),
                                      ('cpu_budget','budget','cpu',4),('memory_budget','budget','memory',5),
                                      ('file_budget','budget','file',5)]:
        records[name]=execute(command(root,run_name,mode),seconds)
    checks={k:records[k]['returncode']==0 for k in ('train_A','train_B','evaluation','memory_budget','file_budget')}
    checks['wall_budget']=records['wall_budget']['wall_timeout']
    checks['cpu_budget']=records['cpu_budget']['returncode'] in (-signal.SIGXCPU,-signal.SIGKILL,128+signal.SIGXCPU,128+signal.SIGKILL) and not records['cpu_budget']['wall_timeout']
    checks['source_unchanged']=(root/'inputs/input').read_text()=='synthetic-public-input'
    checks['separate_output_markers']=all((root/name/'marker').exists() and (root/name/'marker').read_text()==name for name in ('run-A','run-B'))
    result={'kind':'synthetic_isolation_probe','checks':checks,'all_passed':all(checks.values()),'records':records,
            'production_training_runtime_verified':False,'gpu_runtime_verified':False,
            'limitations':['system Python only; no framework or GPU mounts','canary data, not benchmark split','RLIMITs are not cgroup-wide aggregate accounting','network unshared by bwrap, connectivity not separately exercised']}
    (root/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    result=probe(args.output);print(json.dumps({'checks':result['checks'],'all_passed':result['all_passed']}))
    raise SystemExit(0 if result['all_passed'] else 2)
