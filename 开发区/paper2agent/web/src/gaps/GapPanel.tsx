import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api";
import type { Artifact, Stage } from "../types";

// View models for this component; the API adapter owns the wire contract.
export type GapView = {
  id: string;
  revision: number;
  stage: Stage;
  question: string;
  impact: string;
  evidence: { label: string; detail?: string; artifact?: Artifact }[];
  options: {
    id: string;
    label: string;
    description: string;
    impact: string;
    requiresMaterial: boolean;
    requiresAcknowledgement: boolean;
  }[];
};
export type GapDecision = {
  gapId: string;
  revision: number;
  choiceId: string;
  note: string;
  file: File | null;
};
type Props = {
  gap: GapView;
  draftKey: string;
  onResolve: (decision: GapDecision, key: string) => Promise<void>;
  onRefresh: () => Promise<void>;
  onDownload: (id: string) => Promise<void>;
};
type Draft = { choiceId: string; note: string };
export function GapPanel({
  gap,
  draftKey,
  onResolve,
  onRefresh,
  onDownload,
}: Props) {
  const [draft, setDraft] = useState<Draft>(() => {
    try {
      const saved = JSON.parse(sessionStorage.getItem(draftKey) || "null");
      return saved &&
        typeof saved.choiceId === "string" &&
        typeof saved.note === "string"
        ? saved
        : { choiceId: "", note: "" };
    } catch {
      return { choiceId: "", note: "" };
    }
  });
  const [file, setFile] = useState<File | null>(null),
    [confirmed, setConfirmed] = useState(false),
    [submitting, setSubmitting] = useState(false),
    [accepted, setAccepted] = useState(false),
    [message, setMessage] = useState(""),
    [error, setError] = useState("");
  const locked = useRef(false),
    logical = useRef({ signature: "", key: "" }),
    active = useRef(true),
    fileIds = useRef(new WeakMap<File, string>());
  const option = gap.options.find((o) => o.id === draft.choiceId);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  const previousRevision = useRef(gap.revision);
  useEffect(() => {
    if (previousRevision.current === gap.revision) return;
    previousRevision.current = gap.revision;
    setConfirmed(false);
    setAccepted(false);
    setDraft((d) => {
      const next = { ...d, choiceId: "" };
      sessionStorage.setItem(draftKey, JSON.stringify(next));
      return next;
    });
    setMessage("已读取最新问题，请重新选择处理方式并核对影响。");
    logical.current = { signature: "", key: "" };
  }, [gap.revision, draftKey]);
  const change = (next: Draft) => {
    setDraft(next);
    setConfirmed(false);
    setMessage("");
    setError("");
    sessionStorage.setItem(draftKey, JSON.stringify(next));
  };
  async function resolve() {
    if (locked.current || accepted || !option) return;
    if (option.requiresAcknowledgement && !confirmed) {
      setError("请先确认本次选择对实验结论的影响");
      return;
    }
    if (option.requiresMaterial && !file && !draft.note.trim()) {
      setError("请补充材料说明或上传文件");
      return;
    }
    locked.current = true;
    setSubmitting(true);
    setError("");
    setMessage("正在保存选择，请稍候…");
    const generation = gap.revision;
    if (file && !fileIds.current.has(file))
      fileIds.current.set(file, crypto.randomUUID());
    const signature = JSON.stringify([
      gap.id,
      generation,
      draft.choiceId,
      draft.note,
      file ? fileIds.current.get(file) : null,
    ]);
    if (logical.current.signature !== signature)
      logical.current = { signature, key: crypto.randomUUID() };
    try {
      await onResolve(
        {
          gapId: gap.id,
          revision: generation,
          choiceId: draft.choiceId,
          note: draft.note,
          file,
        },
        logical.current.key,
      );
      if (active.current) {
        sessionStorage.removeItem(draftKey);
        setAccepted(true);
        setConfirmed(false);
        setMessage("已保存。正在同步任务恢复状态…");
      }
    } catch (e) {
      if (!active.current) return;
      if (e instanceof ApiError && e.status === 409) {
        setDraft((d) => ({ ...d, choiceId: "" }));
        setConfirmed(false);
        logical.current = { signature: "", key: "" };
        sessionStorage.setItem(
          draftKey,
          JSON.stringify({ ...draft, choiceId: "" }),
        );
        setMessage("");
        setError(
          "问题版本已更新。正在读取最新内容，请重新选择处理方式并核对影响。",
        );
        try {
          await onRefresh();
        } catch {
          if (active.current)
            setError("无法读取最新版本，请点击“刷新问题”后重试。");
        }
      } else {
        setMessage("");
        setError(
          e instanceof Error
            ? e.message
            : "提交未完成，请重试。已有文字和选择已保留。",
        );
      }
    } finally {
      locked.current = false;
      if (active.current) setSubmitting(false);
    }
  }
  return (
    <section className="gap-panel" aria-label="待处理问题">
      <div className="gap-heading">
        <h2>需要你的决定</h2>
        <span className="badge needs_input">
          等待补料 · revision {gap.revision}
        </span>
      </div>
      <p className="gap-question">{gap.question}</p>
      <h3>已查证据</h3>
      {gap.evidence.length ? (
        <ul>
          {gap.evidence.map((e, i) => (
            <li key={i}>
              <span>{e.label}</span>
              {e.detail && <p>{e.detail}</p>}
              {e.artifact && (
                <button
                  type="button"
                  className="quiet"
                  onClick={() =>
                    void onDownload(e.artifact!.artifact_id).catch((e) =>
                      setError(e instanceof Error ? e.message : "证据暂不可用"),
                    )
                  }
                >
                  下载证据 {i + 1}
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p>后端尚未提供证据引用。</p>
      )}
      <div className="notice">
        <strong>可能影响</strong>
        <p>{gap.impact}</p>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void resolve();
        }}
      >
        <fieldset disabled={submitting || accepted}>
          <legend>选择处理方式</legend>
          {gap.options.map((o) => (
            <label className="gap-choice" key={o.id}>
              <input
                type="radio"
                name={"gap-" + gap.id}
                value={o.id}
                checked={draft.choiceId === o.id}
                onChange={() => change({ ...draft, choiceId: o.id })}
              />
              <span>
                <strong>{o.label}</strong>
                <span>{o.description}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {option && (
          <div className="gap-option" aria-live="polite">
            <h3>本次选择的影响</h3>
            <p>{option.impact}</p>
            {option.requiresMaterial && (
              <label>
                补传材料（单文件不超过 2 MiB）
                <input
                  type="file"
                  disabled={submitting || accepted}
                  onChange={(e) => {
                    setFile(e.target.files?.[0] || null);
                    setMessage("");
                    setError("");
                  }}
                />
              </label>
            )}
            <label>
              补充说明
              <textarea
                maxLength={2000}
                value={draft.note}
                disabled={submitting || accepted}
                onChange={(e) => change({ ...draft, note: e.target.value })}
              />
            </label>
            {option.requiresAcknowledgement && (
              <label className="gap-ack">
                <input
                  type="checkbox"
                  disabled={submitting || accepted}
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                />
                我已阅读以上影响，确认按此方案继续
              </label>
            )}
          </div>
        )}
        <p className="muted">
          等待期间可稍后返回。相关执行已暂停；恢复状态以服务端记录为准。
        </p>
        {error && <p role="alert">{error}</p>}
        {message && <p role="status">{message}</p>}
        <div className="gap-actions">
          <button
            disabled={
              submitting ||
              accepted ||
              !option ||
              (!!option?.requiresAcknowledgement && !confirmed)
            }
          >
            {submitting ? "正在提交…" : "保存决定并继续"}
          </button>
          <button
            type="button"
            className="quiet"
            disabled={submitting || accepted}
            onClick={() => {
              setError("");
              void onRefresh().catch(() =>
                setError("刷新未完成，请检查连接后重试。"),
              );
            }}
          >
            刷新问题
          </button>
        </div>
      </form>
    </section>
  );
}
