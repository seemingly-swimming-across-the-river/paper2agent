"""Local acceptance API factory; host-owned cases keep truth outside request bodies."""
import hmac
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
    async def submit(body:Submission,authorization:str|None=Header(default=None)):
        authorize(authorization)
        if body.case_id not in cases:raise HTTPException(404,'case not registered by host')
        case=cases[body.case_id];state=engine.create(case['task'],case['truth'])
        if state['status']=='queued':await client.start_workflow(ConfigurableWorkflow.run,state['run_id'],id='d08-'+state['run_id'],task_queue=queue)
        return state
    @app.get('/tasks/{run_id}')
    async def status(run_id:str,authorization:str|None=Header(default=None)):
        authorize(authorization)
        try:return engine.read(run_id)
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
