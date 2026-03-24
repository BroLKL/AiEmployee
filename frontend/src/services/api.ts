export const BASE_URL = "http://127.0.0.1:8010";

export type DeviceRecord = {
  id: string;
  alias: string;
  platform: string;
  is_mock: boolean;
};

export type TaskRecord = {
  id: string;
  status: string;
  request: {
    device_id: string;
    target_app: string;
    keyword: string;
    execution_mode: string;
    llm_provider: string;
    max_steps: number;
  };
};

export type TaskEvent = {
  ts: string;
  type?: string;
  message?: string;
  step?: number;
  screenshot_path?: string;
  comments_found?: number;
  action?: Record<string, unknown>;
  error?: string;
};

export type TaskIntent = {
  goal: string;
  keyword: string;
  search_term?: string;
  target_audience: string;
  app_hint: string;
  require_contact?: boolean;
  confidence: number;
  summary: string;
};

export type Observation = {
  screenshot_path: string;
  ocr_lines: string[];
  elements: Array<{ text: string; x1: number; y1: number; x2: number; y2: number; clickable: boolean }>;
};

export type OpsPreview = {
  mode: string;
  product_name: string;
  shop_name: string;
  target_platform: string;
  tool_trace: Array<{ tool: string; status: string; summary: string }>;
  content_strategy: Record<string, unknown>;
  asset_plan: Record<string, unknown>;
  note_drafts: Array<Record<string, unknown>>;
  publish_playbook: Record<string, unknown>;
};

export type AgentSessionMessage = {
  id: string;
  role: string;
  content: string;
  kind: string;
  created_at: string;
  meta?: Record<string, unknown>;
};

export type AgentSessionRecord = {
  id: string;
  device_id: string;
  execution_mode: string;
  llm_provider: string;
  target_app: string;
  status: string;
  messages: AgentSessionMessage[];
  tool_calls: Array<Record<string, unknown>>;
  result: Record<string, unknown>;
};

export type AgentMemorySummary = {
  path: string;
  notes_count: number;
  installed_tools_count: number;
  episode_summaries_count?: number;
  latest_notes: Array<Record<string, unknown>>;
  latest_episodes?: Array<Record<string, unknown>>;
  user_profile?: Record<string, unknown>;
  shop_profile?: Record<string, unknown>;
  preferences: Record<string, unknown>;
  updated_at: string;
};

export type MarketingSessionRecord = {
  id: string;
  llm_provider: string;
  state: string;
  brief: Record<string, unknown>;
  brief_confirmed: boolean;
  strategy: Record<string, unknown>;
  drafts: Record<string, unknown>;
  publish_package: Record<string, unknown>;
  missing_slots: string[];
  next_questions: string[];
  evaluator_notes: string[];
  memory_updates: Array<Record<string, unknown>>;
  warnings: string[];
  generation_source: string;
  assistant_message: string;
  action: string;
  session_summary: string;
  handoff_ready: boolean;
  turn_history: Array<Record<string, unknown>>;
  created_at: string;
  updated_at: string;
};

export type MarketingAgentTurnResponse = {
  status: string;
  state: string;
  missing_slots: string[];
  brief: Record<string, unknown>;
  strategy: Record<string, unknown>;
  drafts: Record<string, unknown>;
  publish_package: Record<string, unknown>;
  memory_updates: Array<Record<string, unknown>>;
  next_questions: string[];
  assistant_message: string;
  evaluator_notes: string[];
  generation_source: string;
  warnings: string[];
  action: string;
  session_summary: string;
  handoff_ready: boolean;
  session_id: string;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init
  });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export const api = {
  listDevices: () => request<DeviceRecord[]>("/devices"),
  bindDevice: (payload: { device_id: string; alias?: string; platform?: string; mock?: boolean }) =>
    request<DeviceRecord>("/devices/bind", { method: "POST", body: JSON.stringify(payload) }),
  listTasks: () => request<TaskRecord[]>("/tasks"),
  createTask: (payload: Record<string, unknown>) =>
    request<TaskRecord>("/tasks", { method: "POST", body: JSON.stringify(payload) }),
  createTaskFromChat: (payload: Record<string, unknown>) =>
    request<{ task: TaskRecord; intent: TaskIntent }>("/tasks/from-chat", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  startTask: (taskId: string) => request<{ ok: boolean }>(`/tasks/${taskId}/start`, { method: "POST" }),
  pauseTask: (taskId: string) => request<{ ok: boolean }>(`/tasks/${taskId}/pause`, { method: "POST" }),
  probeDevice: (deviceId: string) =>
    request<{ device_id: string; platform: string; pointer: Record<string, number>; observation: Observation }>(
      `/devices/${deviceId}/probe`
    ),
  doDeviceAction: (deviceId: string, payload: Record<string, unknown>) =>
    request<{ ok: boolean }>(`/devices/${deviceId}/actions`, { method: "POST", body: JSON.stringify(payload) }),
  taskEvents: (taskId: string) => request<{ status: string; events: TaskEvent[] }>(`/tasks/${taskId}/events`),
  taskResult: (taskId: string) => request<{ status: string; result: Record<string, unknown> }>(`/tasks/${taskId}/result`),
  opsPreview: (payload: Record<string, unknown>) =>
    request<OpsPreview>("/ops/preview", { method: "POST", body: JSON.stringify(payload) }),
  createAgentSession: (payload: Record<string, unknown>) =>
    request<AgentSessionRecord>("/agent/sessions", { method: "POST", body: JSON.stringify(payload) }),
  listAgentSessions: () => request<AgentSessionRecord[]>("/agent/sessions"),
  getAgentSession: (sessionId: string) => request<AgentSessionRecord>(`/agent/sessions/${sessionId}`),
  getAgentMemory: () => request<AgentMemorySummary>("/agent/memory"),
  sendAgentMessage: (sessionId: string, payload: Record<string, unknown>) =>
    request<{ ok: boolean; session_id: string; status: string }>(`/agent/sessions/${sessionId}/messages`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  createMarketingSession: (payload: { llm_provider?: string }) =>
    request<MarketingSessionRecord>("/agent/marketing/sessions", { method: "POST", body: JSON.stringify(payload) }),
  listMarketingSessions: () => request<MarketingSessionRecord[]>("/agent/marketing/sessions"),
  getMarketingSession: (sessionId: string) => request<MarketingSessionRecord>(`/agent/marketing/sessions/${sessionId}`),
  marketingTurn: (payload: {
    session_id?: string;
    message: string;
    brief_overrides?: Record<string, unknown>;
    llm_provider?: string;
  }) => request<MarketingAgentTurnResponse>("/agent/marketing/turn", { method: "POST", body: JSON.stringify(payload) })
};
