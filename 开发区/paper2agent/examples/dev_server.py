"""Pinned local Temporal alternative to Compose, with persistent SQLite history."""

import asyncio
import os
from pathlib import Path
from temporalio.testing import WorkflowEnvironment
from backend.config import Settings


async def main():
    s = Settings()
    path = Path(s.database).parent / "temporal.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    async with await WorkflowEnvironment.start_local(
        namespace=s.namespace,
        ip="127.0.0.1",
        port=int(os.getenv("P2A_TEMPORAL_PORT", "7233")),
        dev_server_download_version="v1.10.1",
        dev_server_database_filename=str(path),
    ):
        print(
            f"Temporal ready: {s.temporal_address}, namespace={s.namespace}", flush=True
        )
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
