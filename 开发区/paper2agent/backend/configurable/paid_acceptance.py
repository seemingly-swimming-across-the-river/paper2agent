"""Run one durable approved campaign through real HTTP, Temporal and Worker."""
import argparse,asyncio,json,socket,time
from pathlib import Path
import httpx,uvicorn
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from backend.configurable.paid import PaidTransport,ROOT,CAMPAIGN,MODEL
from backend.configurable.core import Engine
from backend.configurable.cases import CASES
from backend.configurable.flow import Activities,ConfigurableWorkflow
from backend.configurable.api import create_app
from backend.configurable.recompute import recompute
from backend.paid3.provider import _atomic

async def run():
    if (ROOT/'execution-started.json').exists():raise RuntimeError('campaign already started; reconcile, never rerun')
    ROOT.mkdir(parents=True,exist_ok=True)
    _atomic(ROOT/'authorization.json',{'campaign':CAMPAIGN,'model':MODEL,'limit_yuan':'20','scope':'synthetic_only','authorization_source':'user explicit full-flow paid test; budget 20 CNY','max_requests':6,'allowed_cases':list(CASES),'pricing_source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/','input_yuan_per_million_conservative':'9','output_yuan_per_million_conservative':'27'})
    adapter=PaidTransport('/home/heli/.config/paper2agent/deepseek_api_key')
    engine=Engine(ROOT/'runs',adapter,driver_source='deepseek',model=MODEL);acts=Activities(engine)
    # Mandatory real sandbox check before consuming authorization or issuing calls.
    from backend.runner.d10_sandbox import run_fixture
    pre=run_fixture("import os,socket\nassert not os.path.exists('/home')\ntry:\n open('/input/task.py','w')\n raise AssertionError('input writable')\nexcept OSError:pass\ns=socket.socket()\ntry:\n s.connect(('1.1.1.1',80))\n raise AssertionError('network reachable')\nexcept OSError:pass\nprint('isolated')\n",ROOT/'isolation-preflight')
    if pre['status']!='succeeded':raise RuntimeError('preflight failed; no paid calls')
    _atomic(ROOT/'execution-started.json',{'at_unix':time.time(),'campaign':CAMPAIGN})
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    async with await WorkflowEnvironment.start_local(dev_server_download_version='v1.10.1',dev_server_database_filename=str(ROOT/'temporal.sqlite')) as env:
        queue='d08-paid-full-20261129-01'
        async with Worker(env.client,task_queue=queue,workflows=[ConfigurableWorkflow],activities=[acts.stage]):
            app=create_app(engine,env.client,queue,CASES,'local-campaign-only')
            server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='warning'));serving=asyncio.create_task(server.serve())
            try:
                while not server.started:await asyncio.sleep(.025)
                snapshots=[];results=[]
                async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',headers={'Authorization':'Bearer local-campaign-only'}) as http:
                    for name in CASES:
                        response=await http.post('/tasks',json={'case_id':name},headers={'Idempotency-Key':CAMPAIGN+'-'+name});response.raise_for_status();initial=response.json();snapshots.append(initial);rid=initial['run_id']
                        print(json.dumps({'case':name,'run_id':rid,'status':initial['status']}),flush=True)
                        deadline=time.monotonic()+190
                        while time.monotonic()<deadline:
                            current=(await http.get('/tasks/'+rid)).json();snapshots.append(current);_atomic(ROOT/'http-snapshots.json',snapshots)
                            if current['status'] in ('completed','failed','blocked','needs_input'):break
                            await asyncio.sleep(.2)
                        else:raise RuntimeError('workflow outcome unknown; reconcile')
                        handle=env.client.get_workflow_handle('d08-'+rid);await handle.result();history=await handle.fetch_history();(ROOT/(name+'-history.json')).write_text(history.to_json())
                        item={'case':name,'state':current}
                        if current['status']=='completed':item['independent_recalculation']=recompute(engine.path(rid))
                        results.append(item);_atomic(ROOT/'results.json',results)
                        print(json.dumps({'case':name,'run_id':rid,'status':current['status'],'passed':current['machine_passed']}),flush=True)
                        if current['status']!='completed':break
                ledger=json.loads((ROOT/'ledger.json').read_text());estimated=sum(float(r.get('estimated_cost_yuan',0)) for r in ledger['attempts'])
                _atomic(ROOT/'summary.json',{'campaign':CAMPAIGN,'model':MODEL,'limit_yuan':20,'requests':len(ledger['attempts']),'estimated_cost_yuan_conservative':estimated,'actual_cost_yuan':None,'all_cases_completed':len(results)==2 and all(x['state']['status']=='completed' for x in results),'formal_reproduction':False,'purpose':'synthetic full backend flow','results':results})
            finally:server.should_exit=True;await serving

if __name__=='__main__':asyncio.run(run())
