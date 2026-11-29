"""Temporal three-node synthetic paid workflow. Never auto-retry paid activity."""
from datetime import timedelta
from temporalio import activity, workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    import asyncio
    import fcntl
    import os
    from backend.config import Settings
    from backend.api import paid3_gate
    from backend.paid3 import synthetic


class Paid3Activities:
    def __init__(self, settings=None, *, ledger_dir=None, key_file=None, transport=None,
                 sandbox=synthetic.run_fixture, evaluator=synthetic.evaluate_fixture):
        self.settings = settings or Settings()
        self.database = self.settings.database
        self.ledger_dir = ledger_dir or os.getenv('P2A_PAID3_LEDGER')
        self.key_file = key_file or os.getenv('P2A_PAID3_KEY_FILE')
        self.transport = transport
        self.sandbox = sandbox
        self.evaluator = evaluator

    async def _run(self, ids, stage):
        grant = paid3_gate.config(self.settings)
        if (not self.ledger_dir or not self.key_file or grant is None or
                not paid3_gate.claimed(grant) or
                self.ledger_dir != grant['ledger'] or
                self.key_file != os.getenv('P2A_PAID3_KEY_FILE') or
                ids != {'account_id': grant['account_id'], 'run_id': grant['run_id']}):
            raise RuntimeError('paid execution is not locally authorized')
        return await asyncio.to_thread(synthetic.process_stage, ids, self.database,
                                       self.ledger_dir, self.key_file, stage,
                                       transport=self.transport, sandbox=self.sandbox,
                                       evaluator=self.evaluator)

    @activity.defn(name='paid3_intake')
    async def intake(self, ids):
        return await self._run(ids, 'intake')

    @activity.defn(name='paid3_coding')
    async def coding(self, ids):
        return await self._run(ids, 'coding')

    @activity.defn(name='paid3_evaluation')
    async def evaluation(self, ids):
        return await self._run(ids, 'evaluation')

    @activity.defn(name='paid3_mark_uncertain')
    async def mark_uncertain(self, ids):
        return await asyncio.to_thread(self._mark_uncertain, ids)

    def _mark_uncertain(self, ids):
        root = synthetic.run_root(ids, self.database)
        lock_path = root / '.lock'
        if lock_path.is_symlink():
            return {'status': 'unknown'}
        with lock_path.open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {'status': 'unknown'}
            state = synthetic._state(root, ids)
            if state['status'] in ('completed', 'blocked', 'failed'):
                return {'status': state['status']}
            state['status'] = 'blocked'
            state['error_type'] = 'TemporalOutcomeUnknownManualReconciliation'
            for stage in state['stages']:
                if stage['status'] == 'running':
                    stage.update(status='blocked', summary='状态未知，等待人工核对')
            synthetic._save(root, state)
            return {'status': 'blocked'}


@workflow.defn
class Paid3Workflow:
    @workflow.run
    async def run(self, ids: dict):
        try:
            for name in ('paid3_intake', 'paid3_coding', 'paid3_evaluation'):
                result = await workflow.execute_activity(
                    name, ids, start_to_close_timeout=timedelta(seconds=90),
                    retry_policy=RetryPolicy(maximum_attempts=1))
                if result.get('status') != 'succeeded':
                    raise RuntimeError('stage not completed')
            return {'status': 'completed'}
        except Exception:
            try:
                return await workflow.execute_activity(
                    'paid3_mark_uncertain', ids, start_to_close_timeout=timedelta(seconds=10),
                    retry_policy=RetryPolicy(maximum_attempts=1))
            except Exception:
                return {'status': 'unknown'}
