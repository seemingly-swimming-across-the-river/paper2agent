from datetime import timedelta
from temporalio import activity,workflow
from temporalio.common import RetryPolicy
with workflow.unsafe.imports_passed_through():
    import asyncio

class Activities:
    def __init__(self,engine):self.engine=engine
    @activity.defn(name='d08_configurable_stage')
    async def stage(self,args):return await asyncio.to_thread(self.engine.step,args['run_id'],args['stage'])

@workflow.defn
class ConfigurableWorkflow:
    @workflow.run
    async def run(self,run_id:str):
        for stage in ('intake','coding','evaluation'):
            result=await workflow.execute_activity('d08_configurable_stage',{'run_id':run_id,'stage':stage},start_to_close_timeout=timedelta(seconds=60),retry_policy=RetryPolicy(maximum_attempts=1))
            if result['status']!='stage_succeeded':return result
        return result
