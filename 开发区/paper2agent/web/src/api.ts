import type {
  User,
  Created,
  Status,
  Input,
  Task,
  Page,
  Artifact,
  Event as StageEvent,
} from "./types";
import { mockFetch } from "./mock";
import type {
  ReviewState,
  ReviewEvent,
  DecisionInput,
  DecisionReceipt,
} from "./gaps/review-types";
export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: {
      message: string;
      code?: string;
      field_errors?: Record<string, string>;
    },
  ) {
    super(detail.message);
  }
}
export const mockMode =
  new URLSearchParams(location.search).get("mode") !== "api";
const transport = mockMode ? mockFetch : fetch;
let sessionEpoch = 0;
export async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const epoch = sessionEpoch;
  const response = await transport("/api/v1" + path, {
    credentials: "same-origin",
    ...init,
    headers: {
      ...(init.body instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...init.headers,
    },
  });
  if (!response.ok) {
    const detail = await response
      .json()
      .catch(() => ({ message: "请求失败，请重试" }));
    if (
      response.status === 401 &&
      epoch === sessionEpoch &&
      !path.startsWith("/auth/")
    )
      window.dispatchEvent(new Event("session-expired"));
    detail.field_errors = Object.fromEntries(
      Object.entries(detail.field_errors || {}).map(([key, value]) => [
        key.replace(/^body\./, ""),
        value,
      ]),
    );
    throw new ApiError(response.status, detail);
  }
  return response.status === 204 ? (undefined as T) : await response.json();
}
export const api = {
  me: () => request<User>("/auth/me"),
  login: async (email: string, password: string) => {
    const user = await request<User>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    sessionEpoch++;
    return user;
  },
  register: (email: string, password: string) =>
    request("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  logout: async () => {
    await request("/auth/logout", { method: "POST" });
    sessionEpoch++;
  },
  list: (cursor = "") =>
    request<Page>("/tasks?limit=12&cursor=" + encodeURIComponent(cursor)),
  task: (id: string) => request<Task>("/tasks/" + encodeURIComponent(id)),
  create: (input: Input, key: string) =>
    request<Created>("/tasks", {
      method: "POST",
      headers: { "Idempotency-Key": key },
      body: JSON.stringify(input),
    }),
  supplement: (id: string, revision: number, paper_text: string) =>
    request<Created>(`/tasks/${id}/inputs`, {
      method: "POST",
      body: JSON.stringify({ revision, paper_text }),
    }),
  review: (id: string, signal?: AbortSignal) =>
    request<ReviewState>(`/tasks/${encodeURIComponent(id)}/review`, { signal }),
  reviewEvents: (id: string, after = 0, signal?: AbortSignal) =>
    request<{ items: ReviewEvent[]; next_cursor: number }>(
      `/tasks/${encodeURIComponent(id)}/review/events?after=${after}`,
      { signal },
    ),
  decide: (id: string, body: DecisionInput, key: string) =>
    request<DecisionReceipt>(`/tasks/${encodeURIComponent(id)}/decisions`, {
      method: "POST",
      headers: { "Idempotency-Key": key },
      body: JSON.stringify(body),
    }),
  cancel: (id: string) => request(`/tasks/${id}/cancel`, { method: "POST" }),
  upload: async (file: File) => {
    if (file.size > 2 * 1024 * 1024)
      throw new ApiError(413, {
        message: "文件超过 2 MiB，请使用预配的数据引用",
      });
    return request<Artifact>("/artifacts", {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
    });
  },
  download: async (id: string, signal?: AbortSignal) => {
    const epoch = sessionEpoch;
    const r = await transport("/api/v1/artifacts/" + encodeURIComponent(id), {
      credentials: "same-origin",
      signal,
    });
    if (!r.ok) {
      if (r.status === 401 && epoch === sessionEpoch)
        window.dispatchEvent(new Event("session-expired"));
      throw new ApiError(r.status, { message: "文件不可用或会话已过期" });
    }
    return r.blob();
  },
};
export function subscribe(
  id: string,
  onEvent: (e: StageEvent) => void,
  onSync: () => Promise<Status | undefined>,
  onError: () => void,
) {
  let closed = false,
    offline = false,
    cursor = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let source: EventSource | undefined;
  const seen = new Set<number>();
  const terminal = (status: Status | undefined) =>
    !!status && ["succeeded", "failed", "cancelled"].includes(status);
  const stop = () => {
    closed = true;
    clearTimeout(timer);
    source?.close();
    window.removeEventListener("offline", disconnected);
    window.removeEventListener("online", reconnected);
  };
  const accept = (e: StageEvent) => {
    const eventId = Number(e.event_id);
    if (
      closed ||
      e.task_id !== id ||
      !Number.isSafeInteger(eventId) ||
      eventId <= 0 ||
      seen.has(eventId)
    )
      return;
    seen.add(eventId);
    cursor = Math.max(cursor, eventId);
    onEvent({ ...e, event_id: eventId });
  };
  const connect = async () => {
    if (closed || offline) return;
    if (mockMode) {
      try {
        const events = await request<StageEvent[]>(
          `/tasks/${encodeURIComponent(id)}/events?after=${cursor}`,
        );
        events.forEach(accept);
        if (!closed && terminal(await onSync())) {
          stop();
          return;
        }
      } catch {
        if (!closed) onError();
      }
      if (!closed) timer = setTimeout(connect, 1200);
      return;
    }
    const current = new EventSource(
      `/api/v1/tasks/${encodeURIComponent(id)}/events?after=${cursor}`,
      { withCredentials: true },
    );
    source = current;
    current.addEventListener("stage", (message) => {
      if (closed || source !== current) return;
      try {
        accept(JSON.parse((message as MessageEvent).data));
        void onSync();
      } catch {
        onError();
      }
    });
    current.onopen = () => {
      if (!closed) void onSync();
    };
    current.onerror = async () => {
      current.close();
      if (closed || source !== current) return;
      // A closed terminal stream is normal. The snapshot also exposes 401/404.
      const status = await onSync();
      if (closed || source !== current || offline) return;
      if (terminal(status)) {
        stop();
        return;
      }
      onError();
      timer = setTimeout(connect, 1500);
    };
  };
  const disconnected = () => {
    if (closed) return;
    offline = true;
    clearTimeout(timer);
    source?.close();
    source = undefined;
    onError();
  };
  const reconnected = () => {
    if (closed) return;
    offline = false;
    clearTimeout(timer);
    source?.close();
    source = undefined;
    void connect();
  };
  window.addEventListener("offline", disconnected);
  window.addEventListener("online", reconnected);
  void connect();
  return stop;
}
