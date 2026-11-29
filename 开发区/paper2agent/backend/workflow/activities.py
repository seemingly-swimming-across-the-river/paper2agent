"""All I/O is transactional and replay-safe. Activities never invoke a model in demo mode."""

import json
from temporalio import activity
from backend.store import Store, dumps
from backend import review as reviews
from backend.contracts.models import (
    ExperimentSpec,
    RunManifest,
    EvaluationResult,
    ExperimentReport,
)


class Activities:
    def __init__(self, store: Store):
        self.store = store

    @activity.defn
    async def snapshot(self, tid: str) -> dict:
        with self.store.tx() as c:
            row = self.store.get(tid, c=c)
            inp = json.loads(row["input"])
            review = reviews.state(c, row)
            blocked = inp.get("review_scenario") == "traffic_date_conflict" and (
                not review["gaps"] or reviews.pending(c, row)
            )
            return {
                "input": inp,
                "view": json.loads(row["view"]),
                "cancel": bool(row["cancel_requested"]),
                "review_pending": blocked,
            }

    @activity.defn
    async def transition(self, args: dict) -> dict:
        tid, action = args["task_id"], args["action"]
        with self.store.tx() as c:
            row = self.store.get(tid, c=c)
            view = json.loads(row["view"])
            inp = json.loads(row["input"])
            if view["status"] in ("succeeded", "failed", "cancelled"):
                return view
            # The same BEGIN IMMEDIATE transaction serializes cancellation and
            # completion. Never return a nonterminal snapshot for a committed cancel.
            if row["cancel_requested"]:
                action = "cancel"
            review = reviews.state(c, row)
            traffic = inp.get("review_scenario") == "traffic_date_conflict"
            if (
                action in ("start", "finish")
                and traffic
                and (not review["gaps"] or reviews.pending(c, row))
            ):
                action = "needs_input"
            if (
                action in ("start", "finish")
                and args.get("stage") == "coding"
                and traffic
                and review["locked_revision"] != view["revision"]
            ):
                raise ValueError(
                    "Dependent execution requires a locked current specification"
                )
            if (
                action == "start"
                and args.get("stage") == "coding"
                and inp.get("fault_scenario", "none") != "none"
            ):
                action = "injected_failure"
            rev = view["revision"]
            env = {"task_id": tid, "revision": rev}
            stage = args.get("stage", "intake")
            st = next(s for s in view["stages"] if s["stage"] == stage)
            key = f"{rev}:{action}:{stage}"
            if c.execute(
                "SELECT 1 FROM events WHERE task=? AND key=?", (tid, key)
            ).fetchone():
                return view

            def artifact(name, value, media="application/json"):
                data = (dumps(value) if not isinstance(value, str) else value).encode()
                ref = self.store.artifact(c, row, f"{rev}:{name}", data, media)
                view["artifact_refs"].append(ref)
                st["artifact_refs"].append(ref)
                return ref

            if action == "cancel":
                view["status"] = "cancelled"
                view["field_errors"] = {}
                for s in view["stages"]:
                    if s["status"] in ("pending", "running"):
                        s["status"] = "skipped"
                        s["summary"] = "已取消；保留已有演示产物"
            elif action == "needs_input":
                view["status"] = "needs_input"
                view["field_errors"] = {
                    "paper_text": "请补充论文文字或已上传的论文引用"
                }
                st["status"] = "running"
                st["summary"] = "等待材料"
                if traffic and (not review["gaps"] or reviews.pending(c, row)):
                    review = reviews.ensure_gap(self.store, c, row, view, inp)
                    view["field_errors"] = {
                        "traffic_date_identity": review["gaps"][0]["question"]
                    }
                    st["summary"] = "等待用户确认 Traffic 数据身份"
                elif not review["failures"]:
                    reviews.failure(
                        c,
                        row,
                        "input",
                        "missing_input",
                        "缺少论文材料，请补充文字或引用。",
                    )
            elif action == "start":
                view["status"] = "running"
                view["field_errors"] = {}
                st["status"] = "running"
                st["summary"] = "演示处理中"
            elif action == "finish" and stage == "intake":
                spec = ExperimentSpec(
                    **env,
                    input_revision=rev,
                    methods=["演示方法"],
                    baselines=["演示基线"],
                    claims=[
                        {
                            "claim_id": "demo-1",
                            "text": "仅用于链路测试，不证明论文结论",
                            "source": "user_input",
                            "page": None,
                        }
                    ],
                    data=inp["datasets"],
                    parameters={
                        "seed": {"value": 0, "source": "demo"},
                        "purpose": review["purpose"],
                        "decision_ids": [d["decision_id"] for d in review["decisions"]],
                    },
                    metrics=[
                        {"name": "demo_score", "direction": "higher", "tolerance": 0}
                    ],
                    entrypoints={"demo": "python demo.py"},
                    acceptance=["演示三节点完成"],
                    unresolved=["Formal dataset and protocol admission not established"]
                    if traffic
                    else [],
                    budget=inp["budget_profile"],
                ).model_dump(mode="json", by_alias=True)
                spec_ref = artifact("spec", spec)
                artifact(
                    "spec_md",
                    "# 演示规格\n\n仅用于链路测试，不证明论文结论。\n\nseed: 0；demo_score: higher；tolerance: 0。",
                    "text/markdown",
                )
                st["status"] = "succeeded"
                st["summary"] = "演示规格已生成；页码无真实提取"
                review = reviews.state(c, row)
                review["locked_revision"] = rev
                review["spec_versions"].append(
                    {"revision": rev, "spec_ref": spec_ref, "valid": True}
                )
                reviews.save(c, tid, review)
                reviews.event(
                    c,
                    tid,
                    rev,
                    f"{rev}:locked",
                    "spec_locked",
                    "当前规格已锁定；仅执行演示，不授权正式训练",
                )
            elif action == "finish" and stage == "coding":
                code = artifact(
                    "code",
                    "# Demonstration only\nprint('demo_score=1.0')\n",
                    "text/x-python",
                )
                failed = inp["demo_scenario"] != "success"
                log = artifact(
                    "log",
                    "演示作业；未执行真实训练。"
                    + ("模拟失败" if failed else "模拟完成"),
                    "text/plain",
                )
                spec_ref = view["stages"][0]["artifact_refs"][0]
                manifest = RunManifest(
                    **env,
                    trial_id=f"{tid}-r{rev}-demo",
                    spec_ref=spec_ref,
                    code_ref=code,
                    configuration={
                        "mode": "demo",
                        "purpose": review["purpose"],
                        "formal_training_allowed": False,
                    },
                    dependency_lock="Python 3.12.16 stdlib",
                    commands=["python demo.py"],
                    seeds=[0],
                    data_versions=[],
                    attempts=1,
                    exit_status=1 if failed else 0,
                    elapsed_seconds=0,
                    resources={"real_training": False, "model_calls": 0},
                    artifact_refs=[log],
                ).model_dump(mode="json")
                artifact("manifest", manifest)
                if failed:
                    reviews.failure(
                        c,
                        row,
                        "implementation"
                        if inp["demo_scenario"] == "coding_failure"
                        else "environment",
                        inp["demo_scenario"],
                        "模拟代码失败或预算耗尽；请检查失败日志。",
                        step="coding",
                        evidence_refs=[log],
                        recheck="not_run",
                    )
                st["status"] = "failed" if failed else "succeeded"
                st["summary"] = "演示：" + (
                    inp["demo_scenario"] if failed else "代码及清单已生成"
                )
            elif action == "finish" and stage == "evaluation":
                failed = view["stages"][1]["status"] == "failed"
                manifest_ref = view["stages"][1]["artifact_refs"][-1]
                evaluation = EvaluationResult(
                    **env,
                    trial_id=f"{tid}-r{rev}-demo",
                    manifest_ref=manifest_ref,
                    evaluator_version="demo-1.0.0",
                    checks=[{"name": "demo_pipeline", "passed": not failed}],
                    metrics=[]
                    if failed
                    else [
                        {
                            "name": "demo_score",
                            "value": 1.0,
                            "unit": "demo",
                            "source": "synthetic fixture",
                        }
                    ],
                    reason_codes=[inp["demo_scenario"]] if failed else [],
                ).model_dump(mode="json")
                ev = artifact("evaluation", evaluation)
                md = artifact(
                    "report_md",
                    "# 演示报告\n\n没有运行真实训练、模型调用或论文复现。\n\n"
                    + (
                        "用途：替代实验（diagnostic）；不支持原论文数据等价性。\n\n"
                        if review["purpose"] == "diagnostic"
                        else ""
                    )
                    + (
                        "模拟失败：" + inp["demo_scenario"] + "；已保留部分产物。"
                        if failed
                        else "合成指标 demo_score = 1.0，仅验证链路。"
                    ),
                    "text/markdown",
                )
                report = ExperimentReport(
                    **env,
                    evaluation_ref=ev,
                    markdown_ref=md,
                    evidence_index=[
                        {
                            "claim_id": "demo-1",
                            "judgement": "证据不足",
                            "artifact_id": ev["artifact_id"],
                        }
                    ],
                    downloads=list(view["artifact_refs"]),
                ).model_dump(mode="json")
                artifact("report", report)
                st["status"] = "succeeded"
                st["summary"] = "演示失败摘要已生成" if failed else "演示报告已生成"
                view["status"] = "failed" if failed else "succeeded"
            elif action == "injected_failure":
                code = inp["fault_scenario"]
                category = "tool" if code == "tool_timeout" else "environment"
                summary = (
                    "模拟工具超时，请检查工具服务后创建重试任务。"
                    if category == "tool"
                    else "模拟环境依赖缺失，请安装运行依赖后创建重试任务。"
                )
                ref = artifact(
                    "failure_evidence",
                    {"provenance": "demo", "fault_injected": code, "model_calls": 0},
                )
                reviews.failure(
                    c,
                    row,
                    category,
                    code,
                    summary,
                    step=stage,
                    evidence_refs=[ref],
                    action="检查工具服务或依赖并重新运行",
                    recheck="not_run",
                )
                view["status"] = "failed"
                st["status"] = "failed"
                st["summary"] = summary
                args["error_code"] = code
            elif action == "error":
                view["status"] = "failed"
                st["status"] = "failed"
                st["summary"] = "基础设施 Activity 重试耗尽；保留部分产物"
                reviews.failure(
                    c,
                    row,
                    args.get("category", "undetermined"),
                    args.get("error_code", "activity_failed"),
                    st["summary"],
                    step=stage,
                )
            review = reviews.state(c, row)
            review["current_stage"] = stage
            reviews.save(c, tid, review)
            self.store.save_event(
                c,
                row,
                view,
                stage,
                key,
                st["summary"] or "演示已取消",
                args.get("error_code"),
            )
            return view
