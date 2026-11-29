import { purposeLabel } from "./adapter";
import type { ReviewState, ReviewEvent } from "./review-types";
import { provenanceLabel } from "../result-labels";
const categories = {
  input: "输入材料",
  environment: "运行环境",
  tool: "工具",
  driver_model: "驱动模型",
  implementation: "实现",
  evaluation: "评估",
  undetermined: "尚未确定",
};
const stages = {
  intake: "论文理解",
  coding: "代码编写与实验运行",
  evaluation: "评估与展示",
};
export function ReviewSummary({
  review,
  events,
  onDownload,
}: {
  review: ReviewState;
  events: ReviewEvent[];
  onDownload: (id: string) => Promise<void>;
}) {
  return (
    <section className="card" aria-label="补料与恢复记录">
      <h2>补料与恢复记录</h2>
      <dl className="review-facts">
        <div>
          <dt>实验用途</dt>
          <dd>{purposeLabel(review)}</dd>
        </div>
        <div>
          <dt>产物来源</dt>
          <dd>{provenanceLabel(review.artifact_provenance)}</dd>
        </div>
        <div>
          <dt>科学结论</dt>
          <dd>
            {review.scientific_conclusion === "unavailable"
              ? "尚无科学结论"
              : "以授权报告为准"}
          </dd>
        </div>
        <div>
          <dt>正式训练</dt>
          <dd>
            {review.formal_training_allowed ? "已通过后端准入" : "未获准入"}
          </dd>
        </div>
      </dl>
      <p role="status">
        {review.locked_revision === null
          ? "等待规格锁定"
          : `当前规格已锁定 · revision ${review.locked_revision}`}{" "}
        · 从{stages[review.resume_from]}恢复
      </p>
      {review.task_status === "needs_input" &&
        review.gaps.some((g) => g.status === "open") && (
          <p>等待你的材料或选择，相关执行保持暂停。</p>
        )}
      {review.task_status === "needs_input" &&
        !review.gaps.some((g) => g.status === "open") &&
        review.decisions.length > 0 && <p>决定已保存，正在等待工作流恢复。</p>}
      {review.decisions.map((d) => (
        <div className="review-decision" key={d.decision_id}>
          <strong>
            已保存决定：
            {d.choice === "use_alternative" ? "使用替代数据" : "补传演示数据"} ·
            revision {d.from_revision} → {d.to_revision}
          </strong>
          <p>
            来源：认证用户确认 · {new Date(d.timestamp).toLocaleString("zh-CN")}
          </p>
          {d.note && <p>{d.note}</p>}
          <p className="muted">
            {d.validation_scope === "uploaded_sample_only"
              ? "校验范围：仅所上传演示样例内容。"
              : "校验范围：用户确认替代用途，未确认论文数据等价性。"}
          </p>
        </div>
      ))}
      {review.invalidated_artifact_refs.length > 0 && (
        <p>
          已有 {review.invalidated_artifact_refs.length}{" "}
          项旧产物失效，不再作为当前结果依据。
        </p>
      )}
      {!!review.spec_versions.length && (
        <details>
          <summary>规格版本（{review.spec_versions.length}）</summary>
          {review.spec_versions.map((s) => (
            <p key={s.spec_ref.artifact_id}>
              revision {s.revision} · {s.valid ? "有效" : "已失效"}{" "}
              <button
                className="quiet"
                onClick={() => void onDownload(s.spec_ref.artifact_id)}
              >
                下载规格
              </button>
            </p>
          ))}
        </details>
      )}
      {review.failures.length > 0 && (
        <details open={review.task_status === "failed"}>
          <summary>问题与处理记录（{review.failures.length}）</summary>
          {review.failures.map((f) => (
            <article className="review-failure" key={f.failure_id}>
              <h3>
                {categories[f.category]} · {f.code}
              </h3>
              <p>{f.summary}</p>
              <p>首次出现步骤：{f.first_failed_step}</p>
              <p>处理动作：{f.action}</p>
              <p>复验：{f.recheck}</p>
              <p>
                已记录费用：{f.cost} {f.cost_unit}
              </p>
              {f.evidence_refs.map((a, i) => (
                <button
                  className="quiet"
                  key={a.artifact_id}
                  onClick={() => void onDownload(a.artifact_id)}
                >
                  下载问题证据 {i + 1}
                </button>
              ))}
            </article>
          ))}
        </details>
      )}
      {events.length > 0 && (
        <details>
          <summary>补料事件（{events.length}）</summary>
          <ol>
            {events.slice(-50).map((e) => (
              <li key={e.event_id} data-review-event-id={e.event_id}>
                {e.summary} · revision {e.revision}
              </li>
            ))}
          </ol>
        </details>
      )}
    </section>
  );
}
