from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy


@workflow.defn
class DemoWorkflow:
    @workflow.run
    async def run(self, tid: str):
        async def call(name, args):
            return await workflow.execute_activity(
                name,
                args,
                start_to_close_timeout=timedelta(seconds=15),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )

        async def change(action, stage):
            return await call(
                "transition", {"task_id": tid, "action": action, "stage": stage}
            )

        stage = "intake"
        try:
            while True:
                snap = await call("snapshot", tid)
                if snap["cancel"]:
                    return await change("cancel", stage)
                if (
                    snap["input"].get("paper_text") or snap["input"].get("paper_ref")
                ) and not snap.get("review_pending", False):
                    break
                await change("needs_input", "intake")
                await workflow.sleep(1)
            for stage in ("intake", "coding", "evaluation"):
                snap = await call("snapshot", tid)
                if snap["cancel"]:
                    return await change("cancel", stage)
                result = await change("start", stage)
                if result["status"] in ("succeeded", "failed", "cancelled"):
                    return result
                await workflow.sleep(1)
                snap = await call("snapshot", tid)
                if snap["cancel"]:
                    return await change("cancel", stage)
                result = await change("finish", stage)
                if result["status"] in ("succeeded", "failed", "cancelled"):
                    return result
        except Exception as exc:
            from temporalio.exceptions import TimeoutError

            cause = getattr(exc, "cause", None)
            code = (
                "tool_timeout" if isinstance(cause, TimeoutError) else "activity_failed"
            )
            await call(
                "transition",
                {
                    "task_id": tid,
                    "action": "error",
                    "stage": stage,
                    "error_code": code,
                    "category": "tool" if code == "tool_timeout" else "undetermined",
                },
            )
            raise
