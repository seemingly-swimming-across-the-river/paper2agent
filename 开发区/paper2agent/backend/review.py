"""Transactional review state. Contains no provider calls or formal job launcher."""

import csv
import hashlib
import io
import json
import math
from datetime import datetime
from backend.contracts.review import (
    Gap,
    ReviewState,
    FailureRecord,
    Decision,
    DecisionReceipt,
    ReviewEvent,
)
from backend.store import Conflict, dumps, now, uid


class ReviewRejected(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


def state(c, row):
    found = c.execute("SELECT body FROM reviews WHERE task=?", (row["id"],)).fetchone()
    view = json.loads(row["view"])
    if found:
        result = json.loads(found[0])
    else:
        result = ReviewState(
            task_id=row["id"], revision=view["revision"], task_status=view["status"]
        ).model_dump(mode="json")
    result.setdefault("spec_versions", [])
    result["revision"] = view["revision"]
    result["task_status"] = view["status"]
    return result


def save(c, tid, review):
    c.execute(
        "INSERT INTO reviews(task,body) VALUES(?,?) ON CONFLICT(task) DO UPDATE SET body=excluded.body",
        (tid, dumps(review)),
    )


def event(c, tid, revision, key, kind, summary):
    if c.execute(
        "SELECT 1 FROM review_events WHERE task=? AND key=?", (tid, key)
    ).fetchone():
        return
    seq = c.execute(
        "SELECT COALESCE(MAX(seq),0)+1 FROM review_events WHERE task=?", (tid,)
    ).fetchone()[0]
    body = ReviewEvent(
        task_id=tid,
        revision=revision,
        event_id=seq,
        kind=kind,
        timestamp=now(),
        summary=summary,
    ).model_dump(mode="json")
    c.execute("INSERT INTO review_events VALUES(?,?,?,?)", (tid, seq, key, dumps(body)))


def failure(
    c,
    row,
    category,
    code,
    summary,
    step="intake",
    evidence_refs=None,
    action="补齐条件后重新提交",
    recheck="pending",
):
    review = state(c, row)
    item = FailureRecord(
        failure_id=uid(),
        first_failed_step=step,
        category=category,
        code=code,
        summary=summary,
        timestamp=now(),
        evidence_refs=evidence_refs or [],
        action=action,
        recheck=recheck,
    ).model_dump(mode="json")
    review["failures"].append(item)
    save(c, row["id"], review)
    event(
        c,
        row["id"],
        review["revision"],
        item["failure_id"],
        "failure_recorded",
        summary,
    )


def ensure_gap(store, c, row, view, inp):
    review = state(c, row)
    if review["gaps"]:
        return review
    evidence = {
        "provenance": "demo",
        "source": "D08-admission-20261129/traffic-audit.json and ADMISSION-v1.0.0.md",
        "paper_description": "2015–2016 (paper page 13, per D08 audit)",
        "observed_first_timestamp": "2016-07-01T02:00:00",
        "observed_last_timestamp": "2018-07-02T01:00:00",
        "data_sha256": "cb06463d56fa17d87f47027cd9389ceae82a69eddee51cdb61480e120dab0b16",
        "identity_equivalence": "not established",
        "model_response": "simulated",
    }
    ref = store.artifact(
        c, row, "traffic-date-evidence", dumps(evidence).encode(), "application/json"
    )
    review["purpose"] = inp.get("requested_purpose", "demo")
    review["gaps"] = [
        Gap(
            gap_id="traffic-date-identity",
            revision=view["revision"],
            question="Traffic 实际日期为 2016–2018，与论文 2015–2016 不一致，如何处理？",
            evidence_refs=[ref],
            impact="数据身份影响结论；确认前不运行依赖步骤，正式训练仍须独立准入。",
            options=["replace_data", "use_alternative"],
        ).model_dump(mode="json")
    ]
    save(c, row["id"], review)
    failure(
        c,
        row,
        "input",
        "traffic_date_conflict",
        "请补传可校验的演示数据，或确认将现有数据用于替代实验。",
        evidence_refs=[ref],
    )
    event(
        c,
        row["id"],
        view["revision"],
        "traffic-gap",
        "gap_opened",
        review["gaps"][0]["question"],
    )
    return state(c, row)


def pending(c, row):
    return any(g["status"] == "open" for g in state(c, row)["gaps"])


def validate_sample(data):
    # Only verifies uploaded sample content. It never establishes full dataset identity.
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        if (
            not reader.fieldnames
            or reader.fieldnames[0] != "date"
            or len(reader.fieldnames) < 2
        ):
            raise ValueError()
        stamps = []
        for row in reader:
            stamp = datetime.fromisoformat(row["date"])
            if stamp.year not in (2015, 2016):
                raise ValueError()
            if any(not math.isfinite(float(row[k])) for k in reader.fieldnames[1:]):
                raise ValueError()
            if stamps and stamp <= stamps[-1]:
                raise ValueError()
            stamps.append(stamp)
        if len(stamps) < 2:
            raise ValueError()
    except (ValueError, TypeError, KeyError, UnicodeError, csv.Error):
        raise ReviewRejected(
            "invalid_supplement",
            "演示 CSV 需 date 列、有限数值、至少两行递增的 2015–2016 时间；正式数据准入另行核验。",
        )


def submit(store, tid, owner, user_id, body, key):
    rejected = None
    receipt = None
    raw = dumps(body.model_dump(mode="json"))
    digest = hashlib.sha256(raw.encode()).hexdigest()
    with store.tx() as c:
        row = store.get(tid, owner, c)
        view = json.loads(row["view"])
        review = state(c, row)
        old = c.execute(
            "SELECT digest,response FROM decisions WHERE task=? AND idem=?", (tid, key)
        ).fetchone()
        if old:
            if old["digest"] != digest:
                raise Conflict("同幂等键请求不同")
            return json.loads(old["response"])
        if view["revision"] != body.revision:
            raise Conflict("规格版本已更新，请刷新缺口后再提交")
        if view["status"] != "needs_input" or row["cancel_requested"]:
            raise Conflict("仅待补料且未取消时可确认")
        gap = next(
            (
                g
                for g in review["gaps"]
                if g["gap_id"] == body.gap_id and g["status"] == "open"
            ),
            None,
        )
        if gap is None:
            raise Conflict("缺口不存在或已解决")
        try:
            payloads = []
            for ref in body.artifact_refs:
                artifact = c.execute(
                    "SELECT * FROM artifacts WHERE id=? AND owner=?",
                    (ref.artifact_id, owner),
                ).fetchone()
                if (
                    artifact is None
                    or json.loads(artifact["ref"]) != ref.model_dump()
                    or hashlib.sha256(artifact["data"]).hexdigest() != ref.sha256
                ):
                    raise ReviewRejected(
                        "permission_denied",
                        "补料引用未获授权或校验不一致，请重新上传自己的文件。",
                    )
                payloads.append(artifact["data"])
            if body.choice == "replace_data":
                if len(payloads) != 1:
                    raise ReviewRejected(
                        "missing_input", "请上传一个可核验的演示 CSV。"
                    )
                validate_sample(payloads[0])
        except ReviewRejected as exc:
            failure(c, row, "input", exc.code, exc.message)
            rejected = exc
        if rejected is None:
            old_revision = view["revision"]
            original_input = json.loads(row["input"])
            c.execute(
                "INSERT OR IGNORE INTO input_revisions VALUES(?,?,?)",
                (tid, old_revision, row["input"]),
            )
            if body.choice == "replace_data":
                ref = body.artifact_refs[0]
                original_input["datasets"] = [
                    {
                        "ref": ref.uri,
                        "version": ref.sha256,
                        "schema": {"validation_scope": "uploaded_sample_only"},
                    }
                ]
            view["revision"] += 1
            c.execute(
                "INSERT INTO input_revisions VALUES(?,?,?)",
                (tid, view["revision"], dumps(original_input)),
            )
            c.execute(
                "UPDATE tasks SET input=? WHERE id=?", (dumps(original_input), tid)
            )
            gap["status"] = "resolved"
            review["revision"] = view["revision"]
            review["locked_revision"] = None
            for version in review["spec_versions"]:
                version["valid"] = False
            review["purpose"] = (
                "diagnostic" if body.choice == "use_alternative" else "demo"
            )
            decision = Decision(
                decision_id=uid(),
                gap_id=body.gap_id,
                from_revision=old_revision,
                to_revision=view["revision"],
                choice=body.choice,
                actor_user_id=user_id,
                timestamp=now(),
                artifact_refs=body.artifact_refs,
                note=body.note,
                validation_scope="uploaded_sample_only"
                if body.choice == "replace_data"
                else "user_confirmed_alternative_not_paper_equivalence",
            ).model_dump(mode="json")
            review["decisions"].append(decision)
            review["invalidated_artifact_refs"].extend(view["artifact_refs"])
            view["artifact_refs"] = []
            view["field_errors"] = {}
            for st in view["stages"]:
                st.update(
                    status="pending",
                    summary="规格已更新，等待从 intake 重新生成",
                    artifact_refs=[],
                )
            for item in review["failures"]:
                if item["category"] == "input":
                    item["recheck"] = "用户决策已记录；演示输入已校验，正式准入仍未通过"
            save(c, tid, review)
            # Commit the revision, audit, idempotency receipt, and event together.
            store.save_event(
                c,
                row,
                view,
                "intake",
                f"{view['revision']}:decision",
                "补料确认完成，旧规格产物失效，等待重新锁定",
            )
            event(
                c,
                tid,
                view["revision"],
                decision["decision_id"],
                "decision_accepted",
                "用户决策已保存，等待规格锁定",
            )
            receipt = DecisionReceipt(
                task_id=tid,
                decision_id=decision["decision_id"],
                revision=view["revision"],
                status=view["status"],
                resume_from="intake",
            ).model_dump(mode="json")
            c.execute(
                "INSERT INTO decisions VALUES(?,?,?,?)",
                (tid, key, digest, dumps(receipt)),
            )
    if rejected:
        raise rejected
    return receipt
