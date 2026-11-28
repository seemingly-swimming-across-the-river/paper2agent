import type {
  User,
  Input,
  Task,
  Page,
  Artifact,
  Event as StageEvent,
} from "./types";
import { mockFetch } from "./mock";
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
export async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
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
    if (response.status === 401)
      window.dispatchEvent(new Event("session-expired"));
    throw new ApiError(response.status, detail);
  }
  return response.status === 204 ? (undefined as T) : await response.json();
}
export const api = {
  me: () => request<User>("/auth/me"),
  login: (email: string, password: string) =>
    request<User>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  register: (email: string, password: string) =>
    request("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  logout: () => request("/auth/logout", { method: "POST" }),
  list: (cursor = "") =>
    request<Page>("/tasks?limit=12&cursor=" + encodeURIComponent(cursor)),
  task: (id: string) => request<Task>("/tasks/" + encodeURIComponent(id)),
  create: (input: Input, key: string) =>
    request<{ task_id: string }>("/tasks", {
      method: "POST",
      headers: { "Idempotency-Key": key },
      body: JSON.stringify(input),
    }),
  supplement: (id: string, revision: number, paper_text: string) =>
    request<Task>(`/tasks/${id}/inputs`, {
      method: "POST",
      body: JSON.stringify({ revision, paper_text }),
    }),
  cancel: (id: string) => request(`/tasks/${id}/cancel`, { method: "POST" }),
  upload: async (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<Artifact>("/artifacts", { method: "POST", body });
  },
  download: async (id: string) => {
    const r = await transport("/api/v1/artifacts/" + encodeURIComponent(id), {
      credentials: "same-origin",
    });
    if (!r.ok) {
      if (r.status === 401) window.dispatchEvent(new Event("session-expired"));
      throw new ApiError(r.status, { message: "文件不可用或会话已过期" });
    }
    return r.blob();
  },
};
export function subscribe(
  id: string,
  onEvent: (e: StageEvent) => void,
  onSync: () => void,
  onError: () => void,
) {
  let closed = false,
    cursor = "",
    timer: ReturnType<typeof setTimeout>,
    source: EventSource | undefined;
  const seen = new Set<string>();
  const accept = (e: StageEvent) => {
    if (!closed && !seen.has(e.event_id)) {
      seen.add(e.event_id);
      cursor = e.event_id;
      onEvent(e);
    }
  };
  const connect = async () => {
    if (closed) return;
    if (mockMode) {
      try {
        const events = await request<StageEvent[]>(
          `/tasks/${id}/events?after=${cursor}`,
        );
        events.forEach(accept);
        if (!closed) onSync();
      } catch {
        onError();
      }
      if (!closed) timer = setTimeout(connect, 1200);
      return;
    }
    source = new EventSource(
      `/api/v1/tasks/${id}/events?after=${encodeURIComponent(cursor)}`,
      { withCredentials: true },
    );
    source.onmessage = (m) => {
      try {
        accept(JSON.parse(m.data));
        onSync();
      } catch {
        onError();
      }
    };
    source.onopen = () => onSync();
    source.onerror = () => {
      if (!closed) onSync();
      source?.close();
      onError();
      if (!closed) timer = setTimeout(connect, 1500);
    };
  };
  void connect();
  return () => {
    closed = true;
    clearTimeout(timer);
    source?.close();
  };
}
