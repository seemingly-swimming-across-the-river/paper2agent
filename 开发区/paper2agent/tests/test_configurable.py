import asyncio
import copy
import json
import socket
from pathlib import Path
from uuid import uuid4
import httpx
import pytest
import uvicorn
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from backend.configurable.core import Engine,evaluate,digest
from backend.configurable.cases import CASES,substitute
from backend.configurable.flow import Activities,ConfigurableWorkflow
from backend.configurable.api import create_app


def test_independent_metrics_and_schema():
    assert evaluate([1,2,3],[0,0,0],0)=={'passed':False,'mse':14/3,'mae':2.0,'elements':3,'reason':'numeric_comparison','evaluator_version':'nested-numeric-1.0.0'}
    for prediction in ([1],{'a':2},[True,2,3],[float('nan'),2,3]):assert not evaluate(prediction,[1,2,3],0)['passed']


def test_missing_input_blocks_all_model_calls(tmp_path):
    def forbidden(*args):raise AssertionError('must not call')
    engine=Engine(tmp_path,forbidden);task=copy.deepcopy(CASES['prefix_energy']['task']);del task['output_contract']
    state=engine.create(task,[4,13,13,29]);assert state['status']=='needs_input'
    for stage in ('intake','coding','evaluation'):assert engine.step(state['run_id'],stage)['status']=='needs_input'
    assert not list(tmp_path.glob('*/*-request.json'))


def test_environment_failure_precedes_model(tmp_path):
    def forbidden(*args):raise AssertionError('must not call')
    engine=Engine(tmp_path,forbidden,sandbox=lambda *a,**k:{'status':'sandbox_unavailable'})
    state=engine.create(**{'raw':CASES['prefix_energy']['task'],'truth':CASES['prefix_energy']['truth']})
    state=engine.step(state['run_id'],'intake');assert state['status']=='blocked';assert state['events'][-1]['category']=='environment'
    assert not list(tmp_path.glob('*/*-request.json'))


def test_model_unknown_not_retried(tmp_path):
    calls=[]
    def fail(*args):calls.append(1);raise TimeoutError()
    engine=Engine(tmp_path,fail,sandbox=lambda *a,**k:{'status':'succeeded'})
    state=engine.create(CASES['prefix_energy']['task'],CASES['prefix_energy']['truth'])
    for _ in range(2):state=engine.step(state['run_id'],'intake')
    assert state['status']=='blocked' and calls==[1]


def test_no_implicit_paid_channel(tmp_path):
    with pytest.raises(ValueError):Engine(tmp_path,substitute,driver_source='deepseek')


async def test_live_http_temporal_two_structures_and_false_report(tmp_path):
    cases=copy.deepcopy(CASES);cases['bad']=copy.deepcopy(cases['prefix_energy']);cases['bad']['task']['title']='Wrong implementation'
    cases['missing']=copy.deepcopy(cases['prefix_energy']);del cases['missing']['task']['output_contract']
    payloads=[];engine=None
    def transport(stage,payload):
        # No oracle, paths, or expected-output object crosses the model boundary.
        assert 'truth' not in json.dumps(payload) and str(tmp_path) not in json.dumps(payload)
        payloads.append(payload)
        if stage=='evaluation':
            root=engine.path(payload['run_id']);result=json.loads((root/'evaluation.json').read_text())
            assert result['computed_at_unix']<=json.loads((root/'state.json').read_text())['events'][-1]['at_unix']
            return {'summary':'全部成功，独立评分已通过。'} # Deliberately untrustworthy commentary.
        if stage=='coding' and payload['public']['task']['title']=='Wrong implementation':return {'source':'def solve(data): return [0 for _ in data]'}
        return substitute(stage,payload)
    engine=Engine(tmp_path/'runs',transport);acts=Activities(engine)
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    async with await WorkflowEnvironment.start_local(dev_server_download_version='v1.10.1',dev_server_database_filename=str(tmp_path/'temporal.sqlite')) as env:
        queue='d08-'+uuid4().hex
        async with Worker(env.client,task_queue=queue,workflows=[ConfigurableWorkflow],activities=[acts.stage]):
            app=create_app(engine,env.client,queue,cases,'local-test-token')
            server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='warning'));serving=asyncio.create_task(server.serve())
            try:
                for _ in range(200):
                    if server.started:break
                    await asyncio.sleep(.025)
                assert server.started
                async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',headers={'Authorization':'Bearer local-test-token'}) as client:
                    states=[];observed=[]
                    for name in cases:
                        response=await client.post('/tasks',json={'case_id':name});assert response.status_code==200,response.text
                        initial=response.json();run_id=initial['run_id'];observed.append(initial)
                        for _ in range(500):
                            state=(await client.get('/tasks/'+run_id)).json();observed.append(state)
                            if state['status'] in ('completed','failed','needs_input','blocked'):break
                            await asyncio.sleep(.02)
                        states.append(state)
                        if name!='missing':
                            handle=env.client.get_workflow_handle('d08-'+run_id);await handle.result()
                            history=await handle.fetch_history();(tmp_path/(name+'-temporal-history.json')).write_text(history.to_json())
                    assert [s['status'] for s in states]==['completed','completed','failed','needs_input']
                    assert states[2]['machine_passed'] is False
                    for state in states[:3]:
                        root=engine.path(state['run_id']);report=json.loads((root/'report.json').read_text());result=json.loads((root/'evaluation.json').read_text())
                        assert report['machine_passed']==result['passed'] and report['evaluation_sha256']==digest(result)
                        assert report['conclusion']==('checks_passed' if result['passed'] else 'checks_failed')
                        manifest=json.loads((root/'manifest.json').read_text());assert manifest['execution']['sandbox_started']
                        assert [e['stage'] for e in state['events'] if e['status']=='running']==['intake','coding','evaluation']
                    assert (await client.get('/tasks/'+states[0]['run_id']+'/artifacts/truth-private.json')).status_code==404
                    assert (await client.get('/tasks/'+states[0]['run_id']+'/artifacts/evaluation.json')).status_code==200
                    assert (await client.get('/tasks/'+states[0]['run_id'],headers={'Authorization':'Bearer wrong'})).status_code==401
                    (tmp_path/'live-status.json').write_text(json.dumps(observed,indent=2));(tmp_path/'final-states.json').write_text(json.dumps(states,indent=2));(tmp_path/'public-payloads.json').write_text(json.dumps(payloads,indent=2))
            finally:
                server.should_exit=True;await serving
    assert len(payloads)==9
