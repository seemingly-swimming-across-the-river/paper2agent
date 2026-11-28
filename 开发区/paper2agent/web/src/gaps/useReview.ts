import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, mockMode } from "../api";
import type { ReviewState, ReviewEvent } from "./review-types";
import { evidenceSummary } from "./evidence";
export function useReview(taskId: string, userId: string) {
  const [review, setReview] = useState<ReviewState | null>(null),
    [events, setEvents] = useState<ReviewEvent[]>([]),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [unsupported, setUnsupported] = useState(false),
    [evidence, setEvidence] = useState<Record<string, string>>({});
  const refresher = useRef<() => Promise<void>>(async () => {});
  useEffect(() => {
    setReview(null);
    setEvidence({});
    setEvents([]);
    setError("");
    setLoading(false);
    setUnsupported(false);
    if (!taskId || !userId || mockMode) {
      refresher.current = async () => {};
      return;
    }
    let active = true,
      serial = 0,
      cursor = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const seen = new Set<number>();
    const evidenceSeen = new Set<string>();
    let eventsBusy = false;
    const read = async () => {
      const order = ++serial;
      setLoading(true);
      try {
        const state = await api.review(taskId, controller.signal);
        if (!active) return;
        if (active && order === serial) {
          setReview(state);
          setUnsupported(false);
          setError("");
        }
        for (const artifact of state.gaps
          .filter((g) => g.status === "open")
          .flatMap((g) => g.evidence_refs)) {
          if (
            evidenceSeen.has(artifact.artifact_id) ||
            artifact.media_type !== "application/json"
          )
            continue;
          try {
            const blob = await api.download(
              artifact.artifact_id,
              controller.signal,
            );
            if (!active) return;
            const summary = evidenceSummary(JSON.parse(await blob.text()));
            evidenceSeen.add(artifact.artifact_id);
            if (summary)
              setEvidence((old) => ({
                ...old,
                [artifact.artifact_id]: summary,
              }));
          } catch {
            if (!active) return;
          }
        }
        if (!eventsBusy) {
          eventsBusy = true;
          try {
            let page;
            do {
              page = await api.reviewEvents(taskId, cursor, controller.signal);
              if (!active) return;
              const fresh = page.items.filter((e) => !seen.has(e.event_id));
              fresh.forEach((e) => seen.add(e.event_id));
              if (fresh.length) setEvents((old) => [...old, ...fresh]);
              cursor = page.next_cursor;
            } while (page.items.length === 100);
          } finally {
            eventsBusy = false;
          }
        }
        return state;
      } catch (e) {
        if (active && order === serial) {
          if (e instanceof ApiError && e.status === 404) {
            setReview(null);
            setUnsupported(true);
            return null;
          }
          setError("待补事项暂时无法同步，请检查连接或刷新。");
        }
        throw e;
      } finally {
        if (active && order === serial) setLoading(false);
      }
    };
    const refresh = async () => {
      await read();
    };
    refresher.current = refresh;
    const poll = async () => {
      let terminal = false;
      try {
        const state = await read();
        terminal =
          state === null ||
          (!!state &&
            ["succeeded", "failed", "cancelled"].includes(state.task_status));
      } catch {}
      if (active && !terminal) timer = setTimeout(poll, 1200);
    };
    void poll();
    return () => {
      active = false;
      controller.abort();
      serial++;
      clearTimeout(timer);
      refresher.current = async () => {};
    };
  }, [taskId, userId]);
  const refresh = useCallback(() => refresher.current(), []);
  return {
    review: review?.task_id === taskId ? review : null,
    events,
    loading,
    unsupported,
    evidence,
    error,
    refresh,
  };
}
