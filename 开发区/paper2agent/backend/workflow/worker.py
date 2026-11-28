import asyncio
from temporalio.client import Client
from temporalio.worker import Worker
from backend.config import Settings
from backend.store import Store
from backend.workflow.activities import Activities
from backend.workflow.flow import DemoWorkflow


async def main():
    s = Settings()
    acts = Activities(Store(s.database))
    client = await Client.connect(s.temporal_address, namespace=s.namespace)
    async with Worker(
        client,
        task_queue=s.queue,
        workflows=[DemoWorkflow],
        activities=[acts.snapshot, acts.transition],
    ):
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
