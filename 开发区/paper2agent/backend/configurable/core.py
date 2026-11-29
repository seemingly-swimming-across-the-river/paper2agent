"""Configurable synthetic Python jobs. Truth stays host-side; no implicit provider access."""
from __future__ import annotations
import fcntl
import hashlib
import json
import math
from pathlib import Path
import time
from uuid import uuid4
from pydantic import BaseModel,ConfigDict,Field
from backend.runner.d10_sandbox import run_fixture
from backend.paid3.provider import _atomic

class Task(BaseModel):
    model_config=ConfigDict(extra='forbid')
    schema_version: str='d08-configurable-1.0.0'
    title: str=Field(min_length=1,max_length=200)
    material: str=Field(min_length=1,max_length=12000)
    inputs: list | dict
    output_contract: str=Field(min_length=1,max_length=2000)
    tolerance: float=Field(default=1e-9,ge=0,le=1)
    purpose: str='synthetic'
    revision: int=Field(default=1,ge=1)


def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()
def digest(value):return hashlib.sha256(encoded(value)).hexdigest()

def evaluate(prediction,truth,tolerance):
    errors=[]
    def visit(p,t):
        if isinstance(t,dict):
            if not isinstance(p,dict) or p.keys()!=t.keys():raise ValueError('keys differ')
            for key in sorted(t):visit(p[key],t[key])
        elif isinstance(t,list):
            if not isinstance(p,list) or len(p)!=len(t):raise ValueError('shape differs')
            for a,b in zip(p,t):visit(a,b)
        else:
            if type(t) not in (int,float) or type(p) not in (int,float) or not math.isfinite(p) or not math.isfinite(t):raise ValueError('not finite numeric leaves')
            errors.append(abs(p-t))
    try:
        visit(prediction,truth)
        if not errors:raise ValueError('empty output')
        mse=math.fsum(x*x for x in errors)/len(errors);mae=math.fsum(errors)/len(errors)
        if not math.isfinite(mse):raise ValueError('metric overflow')
        return {'passed':max(errors)<=tolerance,'mse':mse,'mae':mae,'elements':len(errors),'reason':'numeric_comparison','evaluator_version':'nested-numeric-1.0.0'}
    except (ValueError,TypeError,OverflowError):return {'passed':False,'mse':None,'mae':None,'reason':'output_contract_mismatch','evaluator_version':'nested-numeric-1.0.0'}


class Engine:
    def __init__(self,root,transport,*,driver_source='local_substitute',model='offline-substitute',sandbox=run_fixture):
        if driver_source!='local_substitute' and not (driver_source=='deepseek' and getattr(transport,'authorized',False)):raise ValueError('new paid authorization and reviewed adapter required')
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
        self.transport=transport;self.driver_source=driver_source;self.model=model;self.sandbox=sandbox
    def path(self,run_id):
        if not isinstance(run_id,str) or len(run_id)!=32 or any(c not in '0123456789abcdef' for c in run_id):raise ValueError('invalid run id')
        return self.root/run_id
    def read(self,run_id):return json.loads((self.path(run_id)/'state.json').read_text())
    def save(self,root,state):_atomic(root/'state.json',state)
    def event(self,root,state,stage,status,**extra):
        state['artifact_refs']=[{'artifact_id':hashlib.sha256((root/name).read_bytes()).hexdigest(),'uri':f'/tasks/{state["run_id"]}/artifacts/{name}','sha256':hashlib.sha256((root/name).read_bytes()).hexdigest(),'size_bytes':(root/name).stat().st_size,'media_type':'text/x-python' if name.endswith('.py') else 'application/json'} for name in ('spec.json','source.py','manifest.json','prediction.json','evaluation.json','report.json') if (root/name).is_file()]
        state['status']=status;state['events'].append({'event_id':len(state['events'])+1,'task_id':state['task_id'],'run_id':state['run_id'],'revision':state['revision'],'stage':stage,'status':status,'at_unix':time.time(),**extra});self.save(root,state)
    def create(self,raw,truth):
        # Missing public critical fields are a task state, not a reason to start a model.
        run_id=uuid4().hex;root=self.path(run_id);root.mkdir(mode=0o700)
        missing=[x for x in ('material','inputs','output_contract') if x not in raw or raw[x] is None or raw[x]=='']
        state={'schema_version':'d08-configurable-1.0.0','task_id':run_id,'run_id':run_id,'revision':raw.get('revision',1),'status':'queued','events':[],'driver_source':self.driver_source,'purpose':'synthetic','formal_reproduction':False,'provider_calls':0,'actual_cost_yuan':0,'machine_passed':None}
        if missing:
            self.event(root,state,'intake','needs_input',missing=missing);return state
        task=Task.model_validate(raw)
        if task.schema_version!='d08-configurable-1.0.0' or task.purpose!='synthetic':raise ValueError('this admission supports synthetic material only')
        if len(encoded(task.model_dump()))>24000 or len(encoded(truth))>24000:raise ValueError('small-job material limit')
        if not evaluate(truth,truth,task.tolerance)['passed']:raise ValueError('invalid host truth')
        _atomic(root/'input.json',task.model_dump());_atomic(root/'truth-private.json',truth);(root/'truth-private.json').chmod(0o600)
        state['input_sha256']=digest(task.model_dump());state['truth_sha256']=digest(truth);self.save(root,state);return state
    def request(self,root,state,stage,public):
        path=root/(stage+'-request.json')
        if path.exists():raise RuntimeError('stage already attempted; reconcile before retry')
        payload={'model':self.model,'stage':stage,'task_id':state['task_id'],'run_id':state['run_id'],'revision':state['revision'],'public':public}
        _atomic(path,payload)
        self.event(root,state,stage,'running',request_sha256=digest(payload))
        started=time.time()
        response=self.transport(stage,payload)
        if not isinstance(response,dict) or len(encoded(response))>70000:raise ValueError('model response invalid')
        _atomic(root/(stage+'-response.json'),{'driver_source':self.driver_source,'model':self.model,'started_at_unix':started,'finished_at_unix':time.time(),'response':response,'billed':self.driver_source=='deepseek'})
        state['provider_calls']=getattr(self.transport,'completed_calls',0)
        if self.driver_source=='deepseek':state['actual_cost_yuan']=None
        return response
    def step(self,run_id,stage):
        root=self.path(run_id)
        with (root/'.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            state=self.read(run_id)
            if state['status']=='running':
                self.event(root,state,stage,'blocked',reason='prior_activity_outcome_unknown',retry_allowed=False);return state
            if state['status'] in ('needs_input','failed','completed','blocked'):return state
            task=json.loads((root/'input.json').read_text())
            if digest(task)!=state['input_sha256']:raise ValueError('input modified')
            failure_category='tool'
            try:
                if stage=='intake':
                    failure_category='environment'
                    pre=self.sandbox("import os\nassert not os.path.exists('/home')\ntry:\n open('/input/task.py','w')\n raise AssertionError('writable')\nexcept OSError: pass\nprint('isolated')\n",root/'preflight')
                    if pre['status']!='succeeded':
                        self.event(root,state,stage,'blocked',category='environment',reason='sandbox_preflight_failed');return state
                    failure_category='driver_model'
                    response=self.request(root,state,stage,{'task':task,'instruction':'Extract objective, output_contract and evidence from material. JSON keys objective, output_contract, evidence, unresolved(list). Do not change output contract.'})
                    if set(response)!={'objective','output_contract','evidence','unresolved'} or not isinstance(response['unresolved'],list) or not all(isinstance(response[k],str) and response[k] for k in ('objective','output_contract','evidence')):raise ValueError('invalid intake schema')
                    if response['unresolved'] or response['output_contract']!=task['output_contract']:
                        self.event(root,state,stage,'needs_input',reason='unresolved_or_changed_contract');return state
                    spec={**response,'task_id':run_id,'run_id':run_id,'revision':task['revision'],'input_sha256':state['input_sha256']}
                    _atomic(root/'spec.json',spec);state['spec_sha256']=digest(spec)
                elif stage=='coding':
                    spec=json.loads((root/'spec.json').read_text())
                    if digest(spec)!=state['spec_sha256']:raise ValueError('spec lock changed')
                    failure_category='driver_model'
                    response=self.request(root,state,stage,{'task':task,'spec':spec,'instruction':'Return exactly a JSON object with one key named source, for example {"source":"def solve(data): ..."}. The Python solve(data) function MUST return a native Python list or dict of numbers, NOT a JSON string. Do not call json.dumps inside solve. No top-level output. Standard library only. No host files or network.'})
                    source=response.get('source')
                    if set(response)!={'source'} or not isinstance(source,str) or len(source.encode())>60000:raise ValueError('invalid source')
                    failure_category='code'
                    compile(source,'candidate.py','exec')
                    harness=source+'\nimport json\nprint(json.dumps(solve(json.loads('+repr(encoded(task['inputs']).decode())+')), allow_nan=False))\n'
                    state['code_sha256']=hashlib.sha256(source.encode()).hexdigest();(root/'source.py').write_text(source)
                    execution=self.sandbox(harness,root/'execution',timeout_seconds=5)
                    _atomic(root/'manifest.json',{'task_id':run_id,'run_id':run_id,'revision':task['revision'],'spec_sha256':state['spec_sha256'],'code_sha256':state['code_sha256'],'input_sha256':state['input_sha256'],'command':['/usr/bin/python3','-I','-B','/input/task.py'],'execution':execution})
                    state['manifest_sha256']=digest(json.loads((root/'manifest.json').read_text()))
                    if execution['status']!='succeeded':
                        self.event(root,state,stage,'failed',category='environment' if execution['status']=='sandbox_unavailable' else 'code',reason=execution['status']);return state
                    prediction=json.loads(execution['stdout']);_atomic(root/'prediction.json',prediction);state['prediction_sha256']=digest(prediction)
                elif stage=='evaluation':
                    failure_category='evaluation'
                    for name,key in [('spec.json','spec_sha256'),('manifest.json','manifest_sha256')]:
                        if digest(json.loads((root/name).read_text()))!=state[key]:raise ValueError('locked artifact changed')
                    if hashlib.sha256((root/'source.py').read_bytes()).hexdigest()!=state['code_sha256']:raise ValueError('locked source changed')
                    manifest=json.loads((root/'manifest.json').read_text())
                    if any(manifest[k]!=state[k] for k in ('task_id','run_id','revision','spec_sha256','code_sha256','input_sha256')):raise ValueError('manifest association mismatch')
                    if (root/'execution/source.py').exists() and hashlib.sha256((root/'execution/source.py').read_bytes()).hexdigest()!=manifest['execution']['source_sha256']:raise ValueError('executed source changed')
                    prediction=json.loads((root/'prediction.json').read_text());truth=json.loads((root/'truth-private.json').read_text())
                    if digest(prediction)!=state['prediction_sha256'] or digest(truth)!=state['truth_sha256']:raise ValueError('evaluation lock changed')
                    result=evaluate(prediction,truth,task['tolerance']);result.update(task_id=run_id,run_id=run_id,revision=task['revision'],prediction_sha256=state['prediction_sha256'],manifest_sha256=state['manifest_sha256'],computed_at_unix=time.time())
                    # Persist authoritative machine result BEFORE any report request.
                    _atomic(root/'evaluation.json',result);state['machine_passed']=result['passed'];self.save(root,state)
                    failure_category='driver_model'
                    response=self.request(root,state,stage,{'evaluation_sha256':digest(result),'metrics':{k:result[k] for k in ('passed','mse','mae','reason')},'instruction':'Explain these already-computed metrics. Return JSON summary only. Do not change pass status. No reference labels or private values are provided.'})
                    if set(response)!={'summary'} or not isinstance(response['summary'],str):raise ValueError('invalid report')
                    report={'task_id':run_id,'run_id':run_id,'revision':task['revision'],'machine_passed':result['passed'],'conclusion':'checks_passed' if result['passed'] else 'checks_failed','model_commentary_untrusted':response['summary'],'evaluation_sha256':digest(result),'formal_reproduction':False}
                    _atomic(root/'report.json',report)
                    self.event(root,state,stage,'completed' if result['passed'] else 'failed',category=None if result['passed'] else 'evaluation');return state
                else:raise ValueError('invalid stage')
                self.event(root,state,stage,'stage_succeeded');return state
            except Exception as exc:
                self.event(root,state,stage,'blocked',category=failure_category,reason=type(exc).__name__,retry_allowed=False);return state
