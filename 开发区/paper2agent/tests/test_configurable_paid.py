import copy,json
import pytest
from backend.configurable.core import Engine
from backend.configurable.cases import CASES,substitute
from backend.configurable.paid import PaidTransport,CAMPAIGN

@pytest.mark.parametrize('name',['source.py','spec.json','manifest.json','prediction.json'])
def test_tampering_blocks_before_report(tmp_path,name):
    def sandbox(source,root,**kwargs):
        root.mkdir();return {'status':'succeeded','stdout':'[4,13,13,29]','source_sha256':'test'}
    calls=[]
    def transport(stage,payload):calls.append(stage);return substitute(stage,payload)
    engine=Engine(tmp_path,transport,sandbox=sandbox);state=engine.create(CASES['prefix_energy']['task'],CASES['prefix_energy']['truth']);rid=state['run_id']
    engine.step(rid,'intake');engine.step(rid,'coding');root=engine.path(rid)
    if name=='source.py':(root/name).write_text('changed')
    else:(root/name).write_text('{}')
    state=engine.step(rid,'evaluation');assert state['status']=='blocked' and calls==['intake','coding']

def test_paid_unknown_never_retries(tmp_path):
    (tmp_path/'authorization.json').write_text(json.dumps({'campaign':CAMPAIGN,'limit_yuan':'20','model':'deepseek-v4-pro','scope':'synthetic_only'}))
    key=tmp_path/'key';key.write_text('fake');key.chmod(0o600);calls=[]
    def fail(*args):calls.append(1);raise TimeoutError()
    adapter=PaidTransport(key,root=tmp_path,transport=fail)
    payload={'task_id':'x','run_id':'x','revision':1,'public':{'task':CASES['prefix_energy']['task'],'instruction':'synthetic'}}
    with pytest.raises(RuntimeError):adapter('intake',payload)
    with pytest.raises(RuntimeError):adapter('intake',payload)
    assert len(calls)==1

async def test_submit_ack_lost_idempotency(tmp_path):
    from backend.configurable.api import create_app
    import httpx
    class Client:
        def __init__(self):self.calls=[]
        async def start_workflow(self,*args,**kwargs):self.calls.append(kwargs['id']);raise TimeoutError()
        def get_workflow_handle(self,*args):return self
        async def describe(self):return {}
    engine=Engine(tmp_path,substitute);client=Client();app=create_app(engine,client,'q',CASES,'token')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local',headers={'Authorization':'Bearer token','Idempotency-Key':'same'}) as http:
        first=(await http.post('/tasks',json={'case_id':'prefix_energy'})).json();second=(await http.post('/tasks',json={'case_id':'prefix_energy'})).json()
        assert first['run_id']==second['run_id'] and len(client.calls)==1
        assert (await http.post('/tasks',json={'case_id':'group_means'})).status_code==409
        assert 'truth_sha256' not in first

def test_interrupted_activity_blocks(tmp_path):
    e=Engine(tmp_path,substitute);s=e.create(CASES['prefix_energy']['task'],CASES['prefix_energy']['truth']);s['status']='running';e.save(e.path(s['run_id']),s)
    assert e.step(s['run_id'],'intake')['status']=='blocked'
