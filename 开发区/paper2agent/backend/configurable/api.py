"""Local acceptance API factory; host-owned cases keep truth outside request bodies."""
import hmac
import fcntl
import hashlib
import json
from backend.paid3.provider import _atomic
from fastapi import FastAPI,HTTPException,Header
from fastapi.responses import FileResponse
from pydantic import BaseModel,ConfigDict
from backend.configurable.flow import ConfigurableWorkflow

class Submission(BaseModel):
    model_config=ConfigDict(extra='forbid')
    case_id:str


def create_app(engine,client,queue,cases,token):
    app=FastAPI()
    def authorize(value):
        if not token or not hmac.compare_digest(value or '', 'Bearer '+token):raise HTTPException(401,'local acceptance authorization required')
    @app.post('/tasks')
    async def submit(body:Submission,authorization:str|None=Header(default=None),idempotency_key:str|None=Header(default=None)):
        authorize(authorization)
        if body.case_id not in cases:raise HTTPException(404,'case not registered by host')
        if engine.driver_source=='deepseek' and not idempotency_key:raise HTTPException(400,'Idempotency-Key required for paid task')
        key=idempotency_key or __import__('uuid').uuid4().hex
        if len(key)>200:raise HTTPException(400,'idempotency key too long')
        index=engine.root/('submit-'+hashlib.sha256(key.encode()).hexdigest()+'.json')
        with (engine.root/'.submission-lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if index.exists():
                row=json.loads(index.read_text())
                if row['case_id']!=body.case_id:raise HTTPException(409,'idempotency key conflict')
                if row['status']=='initializing':raise HTTPException(409,'creation outcome unknown; reconcile')
                state=engine.read(row['run_id'])
                return {**{k:v for k,v in state.items() if k!='truth_sha256'},'dispatch_status':row['status']}
            _atomic(index,{'case_id':body.case_id,'status':'initializing'})
            case=cases[body.case_id];state=engine.create(case['task'],case['truth'])
            row={'case_id':body.case_id,'run_id':state['run_id'],'status':'start_outcome_unknown' if state['status']=='queued' else 'not_dispatched'}
            _atomic(index,row)
        if state['status']=='queued':
            try:
                await client.start_workflow(ConfigurableWorkflow.run,state['run_id'],id='d08-'+state['run_id'],task_queue=queue)
                row['status']='started'
            except Exception:
                # Stable workflow identity can be inspected; never create or resend a second job.
                try:
                    await client.get_workflow_handle('d08-'+state['run_id']).describe()
                    row['status']='started_reconciled'
                except Exception:row['status']='start_outcome_unknown'
            _atomic(index,row)
        return {**{k:v for k,v in state.items() if k!='truth_sha256'},'dispatch_status':row['status']}
    @app.get('/tasks/{run_id}')
    async def status(run_id:str,authorization:str|None=Header(default=None)):
        authorize(authorization)
        try:return {k:v for k,v in engine.read(run_id).items() if k!='truth_sha256'}
        except (FileNotFoundError,ValueError):raise HTTPException(404,'task not found')
    @app.get('/tasks/{run_id}/artifacts/{name}')
    async def artifact(run_id:str,name:str,authorization:str|None=Header(default=None)):
        authorize(authorization)
        if name not in ('spec.json','source.py','manifest.json','prediction.json','evaluation.json','report.json'):raise HTTPException(404,'artifact not exposed')
        try:
            path=engine.path(run_id)/name
            if not path.is_file() or path.is_symlink():raise ValueError()
        except ValueError:raise HTTPException(404,'artifact not found')
        return FileResponse(path)
    return app
