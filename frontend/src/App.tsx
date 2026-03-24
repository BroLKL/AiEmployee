import { useEffect, useMemo, useState } from "react";
import {
  api,
  AgentMemorySummary,
  AgentSessionRecord,
  BASE_URL,
  DeviceRecord,
  MarketingAgentTurnResponse,
  MarketingSessionRecord
} from "./services/api";

function getSessionTitle(session: AgentSessionRecord): string {
  const firstUser = session.messages.find((item) => item.role === "user")?.content?.trim() || "";
  if (!firstUser) return `会话 ${session.id.slice(0, 8)}`;
  return firstUser.length > 18 ? `${firstUser.slice(0, 18)}...` : firstUser;
}

function getRoleLabel(role: string, kind: string): string {
  if (kind === "thought") return "Agent思考";
  if (kind === "tool_result") return "工具结果";
  if (kind === "final") return "Agent结论";
  if (kind === "error") return "Agent错误";
  if (role === "user") return "你";
  if (role === "tool") return "工具";
  return "Agent";
}

function getMarketingSessionTitle(session: MarketingSessionRecord): string {
  const firstUser = session.turn_history.find((item) => String(item.role) === "user");
  const title = String(firstUser?.content || session.brief.product_name || "").trim();
  if (!title) return `营销会话 ${session.id.slice(0, 8)}`;
  return title.length > 18 ? `${title.slice(0, 18)}...` : title;
}

export function App() {
  const [devices, setDevices] = useState<DeviceRecord[]>([]);
  const [agentSessions, setAgentSessions] = useState<AgentSessionRecord[]>([]);
  const [selectedSession, setSelectedSession] = useState<string>("");
  const [agentSession, setAgentSession] = useState<AgentSessionRecord | null>(null);
  const [agentMemory, setAgentMemory] = useState<AgentMemorySummary | null>(null);
  const [agentMessage, setAgentMessage] = useState("帮我找想买保温杯的客户，先找3个，优先购买意向明显的人");
  const [error, setError] = useState<string>("");
  const [isSending, setIsSending] = useState(false);
  const [bindForm, setBindForm] = useState({
    device_id: "windows-local-001",
    alias: "Windows设备",
    platform: "windows",
    mock: false
  });
  const [agentConfig, setAgentConfig] = useState({
    device_id: "windows-local-001",
    execution_mode: "real",
    llm_provider: "deepseek"
  });
  const [marketingSessions, setMarketingSessions] = useState<MarketingSessionRecord[]>([]);
  const [marketingSessionId, setMarketingSessionId] = useState<string>("");
  const [marketingSession, setMarketingSession] = useState<MarketingSessionRecord | null>(null);
  const [marketingMessage, setMarketingMessage] = useState("帮我为小红书店铺做保温杯的种草运营方案");
  const [marketingTurn, setMarketingTurn] = useState<MarketingAgentTurnResponse | null>(null);
  const [marketingSending, setMarketingSending] = useState(false);

  const selectedSessionInfo = useMemo(
    () => agentSessions.find((s) => s.id === selectedSession) || agentSession,
    [agentSessions, selectedSession, agentSession]
  );
  const selectedMarketingSessionInfo = useMemo(
    () => marketingSessions.find((s) => s.id === marketingSessionId) || marketingSession,
    [marketingSessions, marketingSessionId, marketingSession]
  );

  const refreshAll = async () => {
    try {
      const [deviceList, sessions, memory, marketing] = await Promise.all([
        api.listDevices(),
        api.listAgentSessions(),
        api.getAgentMemory(),
        api.listMarketingSessions()
      ]);
      setDevices(deviceList);
      setAgentSessions(sessions);
      setAgentMemory(memory);
      setMarketingSessions(marketing);
      if (!selectedSession && sessions.length > 0) {
        setSelectedSession(sessions[0].id);
      }
      if (!marketingSessionId && marketing.length > 0) {
        setMarketingSessionId(marketing[0].id);
      }
    } catch (e) {
      setError(String(e));
    }
  };

  useEffect(() => {
    refreshAll();
  }, []);

  useEffect(() => {
    setAgentConfig((prev) => ({
      ...prev,
      device_id: bindForm.device_id,
      execution_mode: bindForm.mock ? "mock" : "real"
    }));
  }, [bindForm.device_id, bindForm.mock]);

  useEffect(() => {
    if (!selectedSession) return;
    const timer = setInterval(async () => {
      try {
        const [session, sessions, memory] = await Promise.all([
          api.getAgentSession(selectedSession),
          api.listAgentSessions(),
          api.getAgentMemory()
        ]);
        setAgentSession(session);
        setAgentSessions(sessions);
        setAgentMemory(memory);
      } catch {
        // ignore polling error
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [selectedSession]);

  useEffect(() => {
    if (!marketingSessionId) return;
    const timer = setInterval(async () => {
      try {
        const [session, sessions, memory] = await Promise.all([
          api.getMarketingSession(marketingSessionId),
          api.listMarketingSessions(),
          api.getAgentMemory()
        ]);
        setMarketingSession(session);
        setMarketingSessions(sessions);
        setAgentMemory(memory);
      } catch {
        // ignore polling error
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [marketingSessionId]);

  const handleBind = async () => {
    setError("");
    try {
      await api.bindDevice(bindForm);
      await refreshAll();
    } catch (e) {
      setError(String(e));
    }
  };

  const handleNewSession = async () => {
    setError("");
    try {
      const session = await api.createAgentSession({
        device_id: agentConfig.device_id,
        execution_mode: agentConfig.execution_mode,
        llm_provider: agentConfig.llm_provider,
        target_app: "xiaohongshu_web"
      });
      setAgentSession(session);
      setSelectedSession(session.id);
      await refreshAll();
    } catch (e) {
      setError(String(e));
    }
  };

  const handleSend = async () => {
    if (!agentMessage.trim()) return;
    setError("");
    setIsSending(true);
    try {
      let sessionId = selectedSession;
      if (!sessionId) {
        const session = await api.createAgentSession({
          device_id: agentConfig.device_id,
          execution_mode: agentConfig.execution_mode,
          llm_provider: agentConfig.llm_provider,
          target_app: "xiaohongshu_web"
        });
        sessionId = session.id;
        setSelectedSession(session.id);
        setAgentSession(session);
      }
      await api.sendAgentMessage(sessionId, { content: agentMessage.trim() });
      const session = await api.getAgentSession(sessionId);
      setAgentSession(session);
      await       refreshAll();
      setAgentMessage("");
    } catch (e) {
      setError(String(e));
    } finally {
      setIsSending(false);
    }
  };

  const handleMarketingSend = async () => {
    if (!marketingMessage.trim()) return;
    setError("");
    setMarketingSending(true);
    try {
      const res = await api.marketingTurn({
        session_id: marketingSessionId || undefined,
        message: marketingMessage.trim(),
        llm_provider: agentConfig.llm_provider
      });
      setMarketingTurn(res);
      setMarketingSessionId(res.session_id);
      const [memory, session, sessions] = await Promise.all([
        api.getAgentMemory(),
        api.getMarketingSession(res.session_id),
        api.listMarketingSessions()
      ]);
      setMarketingSession(session);
      setMarketingSessions(sessions);
      setMarketingMessage("");
      setAgentMemory(memory);
    } catch (e) {
      setError(String(e));
    } finally {
      setMarketingSending(false);
    }
  };

  const handleNewMarketingSession = async () => {
    setError("");
    try {
      const s = await api.createMarketingSession({ llm_provider: agentConfig.llm_provider });
      setMarketingSessionId(s.id);
      setMarketingSession(s);
      setMarketingTurn(null);
      await refreshAll();
    } catch (e) {
      setError(String(e));
    }
  };

  return (
    <main className="agent-app">
      <header className="agent-header">
        <div>
          <h1>AI Employee Agent</h1>
          <p>持续对话、持续理解、持续调用工具，而不是一次性创建任务。</p>
        </div>
        <div className="agent-header-meta">
          <span>后端：{BASE_URL}</span>
          <button onClick={refreshAll}>刷新</button>
        </div>
      </header>

      {error ? <div className="agent-error">{error}</div> : null}

      <section className="agent-toolbar">
        <div className="agent-toolbar-block">
          <strong>设备</strong>
          <select
            value={bindForm.platform}
            onChange={(e) => {
              const platform = e.target.value;
              setBindForm((prev) => ({
                ...prev,
                platform,
                device_id: platform === "windows" ? "windows-local-001" : "mock-android-001",
                alias: platform === "windows" ? "Windows设备" : "模拟设备",
                mock: platform !== "windows"
              }));
            }}
          >
            <option value="windows">windows</option>
            <option value="android">android</option>
          </select>
          <input value={bindForm.device_id} onChange={(e) => setBindForm({ ...bindForm, device_id: e.target.value })} />
          <input value={bindForm.alias} onChange={(e) => setBindForm({ ...bindForm, alias: e.target.value })} />
          <label className="agent-checkbox">
            <input type="checkbox" checked={bindForm.mock} onChange={(e) => setBindForm({ ...bindForm, mock: e.target.checked })} />
            Mock
          </label>
          <button onClick={handleBind}>绑定设备</button>
        </div>

        <div className="agent-toolbar-block">
          <strong>Agent</strong>
          <select value={agentConfig.execution_mode} onChange={(e) => setAgentConfig({ ...agentConfig, execution_mode: e.target.value })}>
            <option value="real">real</option>
            <option value="mock">mock</option>
          </select>
          <select value={agentConfig.llm_provider} onChange={(e) => setAgentConfig({ ...agentConfig, llm_provider: e.target.value })}>
            <option value="deepseek">deepseek</option>
            <option value="openai">openai</option>
          </select>
          <button onClick={handleNewSession}>新建对话</button>
        </div>
      </section>

      <section className="marketing-section">
        <div className="panel marketing-panel">
          <div className="panel-title">小红书营销运营 Agent（V2）</div>
          <p className="marketing-hint">
            先澄清商品与目标，再依次确认 Brief、生成策略、生成草稿，并支持恢复历史会话。会话：
            {marketingSessionId ? ` ${marketingSessionId.slice(0, 8)}…` : " 未创建"}
          </p>
          <div className="row wrap marketing-toolbar">
            <button type="button" onClick={handleNewMarketingSession}>
              新建营销会话
            </button>
            <div className="marketing-session-list">
              {marketingSessions.map((session) => (
                <button
                  key={session.id}
                  type="button"
                  className={`marketing-session-chip ${marketingSessionId === session.id ? "active" : ""}`}
                  onClick={async () => {
                    setMarketingSessionId(session.id);
                    setMarketingSession(session);
                    setMarketingTurn(null);
                    try {
                      const detail = await api.getMarketingSession(session.id);
                      setMarketingSession(detail);
                    } catch {
                      // ignore refresh error
                    }
                  }}
                >
                  {getMarketingSessionTitle(session)} / {session.state}
                </button>
              ))}
            </div>
          </div>
          <textarea
            value={marketingMessage}
            onChange={(e) => setMarketingMessage(e.target.value)}
            rows={3}
            placeholder="例如：店铺名某某、主推保温杯，想要种草和咨询转化"
            style={{ width: "100%", marginBottom: 8 }}
          />
          <div className="chat-actions">
            <span>
              状态：{selectedMarketingSessionInfo?.state ?? marketingTurn?.state ?? "—"} / {marketingTurn?.status ?? "—"}
              {selectedMarketingSessionInfo?.generation_source ? ` / 来源：${selectedMarketingSessionInfo.generation_source}` : ""}
            </span>
            <button type="button" onClick={handleMarketingSend} disabled={marketingSending}>
              {marketingSending ? "处理中..." : "发送"}
            </button>
          </div>
          <div className="marketing-layout">
            <div className="marketing-history">
              <div className="marketing-subtitle">营销会话时间线</div>
              <div className="marketing-timeline">
                {selectedMarketingSessionInfo?.turn_history?.length ? (
                  selectedMarketingSessionInfo.turn_history.map((item, i) => (
                    <div key={`${String(item.ts)}-${i}`} className={`chat-item role-${String(item.role) === "user" ? "user" : "assistant"}`}>
                      <div className="chat-label">
                        {String(item.role) === "user" ? "你" : "营销Agent"} / {String(item.state || "")}
                      </div>
                      <div className="chat-content">{String(item.content || "")}</div>
                    </div>
                  ))
                ) : (
                  <div className="empty-tip">还没有营销会话记录，先发送一条具体商品任务。</div>
                )}
              </div>
            </div>
            <div className="marketing-results">
              {marketingTurn?.assistant_message || selectedMarketingSessionInfo?.assistant_message ? (
            <div className="marketing-reply">
              <strong>Agent</strong>
              <div className="chat-content" style={{ marginTop: 6 }}>
                    {marketingTurn?.assistant_message || selectedMarketingSessionInfo?.assistant_message}
              </div>
            </div>
          ) : null}
              {(marketingTurn?.missing_slots?.length || selectedMarketingSessionInfo?.missing_slots?.length) ? (
            <div className="marketing-missing">
              <strong>待补充</strong>：
                  {(marketingTurn?.missing_slots || selectedMarketingSessionInfo?.missing_slots || []).join("、")}
                  {(marketingTurn?.next_questions?.length || selectedMarketingSessionInfo?.next_questions?.length) ? (
                <ul>
                      {(marketingTurn?.next_questions || selectedMarketingSessionInfo?.next_questions || []).map((q, i) => (
                    <li key={i}>{q}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
              {(marketingTurn?.evaluator_notes?.length || selectedMarketingSessionInfo?.evaluator_notes?.length) ? (
            <div className="marketing-eval">
              <strong>评估</strong>
              <ul>
                    {(marketingTurn?.evaluator_notes || selectedMarketingSessionInfo?.evaluator_notes || []).map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            </div>
          ) : null}
              {(marketingTurn?.warnings?.length || selectedMarketingSessionInfo?.warnings?.length) ? (
                <div className="marketing-warnings">
                  <strong>提示</strong>
                  <ul>
                    {(marketingTurn?.warnings || selectedMarketingSessionInfo?.warnings || []).map((warning, i) => (
                      <li key={i}>{warning}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {(marketingTurn?.memory_updates?.length || selectedMarketingSessionInfo?.memory_updates?.length) ? (
                <div className="marketing-memory-updates">
                  <strong>本轮记忆更新</strong>
                  <pre>{JSON.stringify(marketingTurn?.memory_updates || selectedMarketingSessionInfo?.memory_updates || [], null, 2)}</pre>
                </div>
              ) : null}
              <div className="marketing-structured-grid">
                <div className="panel">
                  <div className="panel-title">Brief</div>
                  <pre>{JSON.stringify(marketingTurn?.brief || selectedMarketingSessionInfo?.brief || {}, null, 2)}</pre>
                </div>
                <div className="panel">
                  <div className="panel-title">策略</div>
                  <pre>{JSON.stringify(marketingTurn?.strategy || selectedMarketingSessionInfo?.strategy || {}, null, 2)}</pre>
                </div>
                <div className="panel">
                  <div className="panel-title">草稿</div>
                  <pre>{JSON.stringify(marketingTurn?.drafts || selectedMarketingSessionInfo?.drafts || {}, null, 2)}</pre>
                </div>
                <div className="panel">
                  <div className="panel-title">发布包</div>
                  <pre>{JSON.stringify(marketingTurn?.publish_package || selectedMarketingSessionInfo?.publish_package || {}, null, 2)}</pre>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="agent-shell">
        <aside className="agent-sidebar">
          <div className="panel">
            <div className="panel-title">会话列表</div>
            <div className="session-list">
              {agentSessions.length === 0 ? <div className="empty-tip">还没有对话，先发一条消息开始。</div> : null}
              {agentSessions.map((session) => (
                <button
                  key={session.id}
                  className={`session-item ${selectedSession === session.id ? "active" : ""}`}
                  onClick={() => setSelectedSession(session.id)}
                >
                  <div className="session-title">{getSessionTitle(session)}</div>
                  <div className="session-meta">
                    <span>{session.status}</span>
                    <span>{session.device_id}</span>
                  </div>
                </button>
              ))}
            </div>
          </div>

          <div className="panel">
            <div className="panel-title">长期记忆</div>
            <div className="memory-summary">
              <div>文件：{agentMemory?.path || "未生成"}</div>
              <div>长期笔记：{agentMemory?.notes_count ?? 0}</div>
              <div>任务摘要：{agentMemory?.episode_summaries_count ?? 0}</div>
              <div>已装工具：{agentMemory?.installed_tools_count ?? 0}</div>
            </div>
            <pre>{JSON.stringify(agentMemory ?? {}, null, 2)}</pre>
          </div>
        </aside>

        <section className="agent-main">
          <div className="panel chat-panel">
            <div className="panel-title">持续对话</div>
            <div className="chat-log">
              {selectedSessionInfo?.messages?.length ? (
                selectedSessionInfo.messages.map((message) => (
                  <div key={message.id} className={`chat-item role-${message.role} kind-${message.kind}`}>
                    <div className="chat-label">{getRoleLabel(message.role, message.kind)}</div>
                    <div className="chat-content">{message.content}</div>
                  </div>
                ))
              ) : (
                <div className="empty-tip">直接输入你的目标，Agent 会持续理解并在会话里多轮调用工具。</div>
              )}
            </div>
            <div className="chat-input">
              <textarea
                value={agentMessage}
                onChange={(e) => setAgentMessage(e.target.value)}
                placeholder="例如：帮我找想买保温杯的客户，先找3个，优先购买意向明显的人。或者：记住我们主卖保温杯，后续优先按小红书运营场景处理。"
                rows={5}
              />
              <div className="chat-actions">
                <span>
                  当前会话：{selectedSessionInfo ? `${getSessionTitle(selectedSessionInfo)} (${selectedSessionInfo.status})` : "未开始"}
                </span>
                <button onClick={handleSend} disabled={isSending}>
                  {isSending ? "发送中..." : "发送"}
                </button>
              </div>
            </div>
          </div>
        </section>

        <aside className="agent-rightbar">
          <div className="panel">
            <div className="panel-title">工具轨迹</div>
            <pre>{JSON.stringify(selectedSessionInfo?.tool_calls ?? [], null, 2)}</pre>
          </div>

          <div className="panel">
            <div className="panel-title">Agent 结果</div>
            <pre>{JSON.stringify(selectedSessionInfo?.result ?? {}, null, 2)}</pre>
          </div>

          <div className="panel">
            <div className="panel-title">已绑定设备</div>
            <div className="device-list">
              {devices.map((device) => (
                <div key={device.id} className="device-item">
                  <div>{device.alias}</div>
                  <div>{device.id}</div>
                  <div>
                    {device.platform} / {device.is_mock ? "mock" : "real"}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </aside>
      </section>
    </main>
  );
}
