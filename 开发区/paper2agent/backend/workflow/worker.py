import asyncio
from temporalio.client import Client
from temporalio.worker import Worker
from backend.config import Settings
from backend.store import Store
from backend.workflow.activities import Activities
from backend.workflow.flow import DemoWorkflow
from backend.d10.temporal_flow import D10Activities, D10Workflow


async def main():
    s = Settings()
    acts = Activities(Store(s.database))
    d10 = D10Activities(s)
    client = await Client.connect(s.temporal_address, namespace=s.namespace)
    async with Worker(
        client,
        task_queue=s.queue,
        workflows=[DemoWorkflow, D10Workflow],
        activities=[acts.snapshot, acts.transition, d10.inspect, d10.apply, d10.mark_uncertain],
    ):
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
