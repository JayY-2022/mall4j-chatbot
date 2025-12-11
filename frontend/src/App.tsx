import React, { useCallback, useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./App.css";

type Config = {
  default_llm_model: string;
  llm_api_base?: string | null;
  llm_api_key?: string | null;
  langfuse_host?: string | null;
  langfuse_public_key?: string | null;
  langfuse_secret_key?: string | null;
  mem0_url?: string | null;
  mem0_token?: string | null;
  mem0_org_id?: string | null;
  mem0_project_id?: string | null;
  mcp_servers: string[];
  commerce_mcp_url?: string | null;
  commerce_mcp_api_key?: string | null;
  api_base_path: string;
};

type ConfigTabKey = "entry" | "observability" | "memory" | "tools" | "api-keys";
type Status = "idle" | "checking" | "ok" | "fail";
type StatusDetail = { status: Status; message?: string };
type McpToolInfo = {
  name: string;
  description?: string;
  inputSchema?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
};
type ToolMap = Record<string, McpToolInfo[]>;
type McpStatusMap = Record<string, StatusDetail>;

type ApiKey = {
  id: string;
  key?: string; // Only present when newly created
  name?: string | null;
  description?: string | null;
  created_at: number;
  last_used_at?: number | null;
  is_active: boolean;
};

type SessionItem = {
  id: string;
  user_id: string;
  title?: string | null;
  memory_enabled?: boolean;
  summary?: string | null;
  deleted?: number | null;
  created_at: number;
  updated_at: number;
};

type MessageRecord = {
  role: "user" | "assistant" | "system";
  content: string;
  created_at: number;
};

const defaultConfig: Config = {
  default_llm_model: "gpt-4o-mini",
  api_base_path: "/api",
  mcp_servers: [],
};

const configTabs: { key: ConfigTabKey; label: string; hint: string }[] = [
  { key: "entry", label: "基础入口", hint: "默认 LLM · API 地址/Key" },
  { key: "observability", label: "观测&提示", hint: "Langfuse" },
  { key: "memory", label: "记忆&模拟", hint: "mem0 / Mock" },
  { key: "tools", label: "工具接口", hint: "MCP 多端点" },
  { key: "api-keys", label: "API 密钥", hint: "生成和管理 API Keys" },
];

const normalizeApiBase = (base?: string | null) => {
  const fallback = (base || defaultConfig.api_base_path || "/api").trim();
  const normalized = fallback.endsWith("/") ? fallback.slice(0, -1) : fallback;
  return normalized.startsWith("/") ? normalized : `/${normalized}`;
};

const trimUrl = (url: string) => url.replace(/\/$/, "");

// Debug phase: pin a fixed demo user id so backend prompts/tool calls receive a stable userId
const DEBUG_USER_ID = "0fe1676cfd0c4f8ca31387d007a010b4";

const SendIcon: React.FC = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden>
    <path d="M4 12h9" stroke="#fff" strokeWidth="1.6" strokeLinecap="round" />
    <path d="M11 5 19 12l-8 7V5Z" fill="#fff" />
  </svg>
);

const GearIcon: React.FC = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden>
    <path
      d="M12 9.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6Zm-8.5 2.8c0-.5.05-.94.15-1.38l2.02-.33c.16-.5.39-.98.68-1.4L5.3 6.6A7.98 7.98 0 0 1 8 5.2l1.37 1.21c.44-.2.92-.36 1.42-.45l.44-1.98c.25-.02.5-.03.77-.03.26 0 .52.01.77.03l.44 1.98c.5.09.98.25 1.42.45L16 5.2c.97.44 1.84 1.06 2.57 1.84l-1.05 1.67c.29.42.52.9.68 1.4l2.02.33c.1.44.15.88.15 1.38 0 .47-.05.94-.15 1.38l-2.02.33a5.8 5.8 0 0 1-.68 1.4l1.05 1.67a7.98 7.98 0 0 1-2.57 1.84l-1.38-1.22c-.44.2-.92.36-1.42.45l-.44 1.98a8.5 8.5 0 0 1-1.54 0l-.44-1.98a5.8 5.8 0 0 1-1.42-.45L8 18.8a7.98 7.98 0 0 1-2.7-1.78L6.35 15.3a5.8 5.8 0 0 1-.68-1.4l-2.02-.33c-.1-.44-.15-.91-.15-1.37Z"
      stroke="#0f172a"
      strokeWidth="1.2"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

const App: React.FC = () => {
  const [userId, setUserId] = useState<string>(() => {
    localStorage.setItem("demo_user_id", DEBUG_USER_ID);
    return DEBUG_USER_ID;
  });
  const [message, setMessage] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [chatLog, setChatLog] = useState<{ from: "user" | "assistant" | "system"; text: string; ts: number }[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [memoryEnabled, setMemoryEnabled] = useState(false);

  const [config, setConfig] = useState<Config>(defaultConfig);
  const [configTab, setConfigTab] = useState<ConfigTabKey>("entry");
  const [effectiveApiBase, setEffectiveApiBase] = useState<string>(() => normalizeApiBase(defaultConfig.api_base_path));
  const [loadingConfig, setLoadingConfig] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [errors, setErrors] = useState<string[]>([]);

  const [llmStatus, setLlmStatus] = useState<StatusDetail>({ status: "idle" });
  const [langfuseStatus, setLangfuseStatus] = useState<StatusDetail>({ status: "idle" });
  const [mem0Status, setMem0Status] = useState<StatusDetail>({ status: "idle" });
  const [mcpStatus, setMcpStatus] = useState<McpStatusMap>({});
  const [mcpTools, setMcpTools] = useState<ToolMap>({});
  const [newMcpInput, setNewMcpInput] = useState("");
  const [apiKeys, setApiKeys] = useState<ApiKey[]>([]);
  const [loadingApiKeys, setLoadingApiKeys] = useState(false);
  const [newApiKeyName, setNewApiKeyName] = useState("");
  const [newApiKeyDescription, setNewApiKeyDescription] = useState("");
  const [newlyCreatedKey, setNewlyCreatedKey] = useState<string | null>(null);

  const buildUrl = useCallback(
    (path: string) => {
      const suffix = path.startsWith("/") ? path : `/${path}`;
      return `${effectiveApiBase}${suffix}`;
    },
    [effectiveApiBase]
  );

  const validateConfig = useCallback(() => {
    const issues: string[] = [];
    if (!config.default_llm_model.trim()) issues.push("默认 LLM 模型不能为空。");
    if (!config.api_base_path.trim()) issues.push("API 基路径不能为空。");
    else if (!config.api_base_path.trim().startsWith("/")) issues.push("API 基路径需要以 / 开头。");

    const maybeUrlFields: Array<[string | null | undefined, string]> = [
      [config.llm_api_base, "LLM API Base"],
      [config.langfuse_host, "Langfuse Host"],
      [config.mem0_url, "mem0 地址"],
    ];

    maybeUrlFields.forEach(([value, label]) => {
      if (value && value.trim()) {
        try {
          new URL(value);
        } catch (err) {
          issues.push(`${label} 不是有效的 URL。`);
        }
      }
    });

    if (config.mem0_url && !config.mem0_token) {
      issues.push("mem0 已填写地址，请补充认证 Token。");
    }

    if (!config.llm_api_key) {
      issues.push("LLM API Key 不能为空。");
    }

    if (config.langfuse_host && (!config.langfuse_public_key || !config.langfuse_secret_key)) {
      issues.push("Langfuse Host 填写后需同时提供 Public / Secret Key。");
    }

    return issues;
  }, [config]);

  useEffect(() => {
    const load = async () => {
      setLoadingConfig(true);
      try {
        const res = await fetch(buildUrl("/config"));
        if (!res.ok) throw new Error("load failed");
        const data = await res.json();
        setConfig((prev) => ({
          ...prev,
          ...data,
          // 保留 mcp_servers 列表
          mcp_servers: data.mcp_servers ?? prev.mcp_servers ?? [],
          llm_api_key: data.llm_api_key ?? null,
          mem0_token: data.mem0_token ?? null,
          mem0_org_id: data.mem0_org_id ?? null,
          mem0_project_id: data.mem0_project_id ?? null,
          commerce_mcp_url: data.commerce_mcp_url ?? null,
          commerce_mcp_api_key: data.commerce_mcp_api_key ?? null,
        }));
        setEffectiveApiBase(normalizeApiBase(data.api_base_path));
      } catch (err) {
        console.error("load config failed", err);
        setSaveMessage("加载配置失败，请检查后端是否运行。");
      } finally {
        setLoadingConfig(false);
      }
    };

    load();
  }, [buildUrl]);

  const loadSessions = useCallback(async () => {
    setLoadingSessions(true);
    try {
      const res = await fetch(buildUrl(`/sessions?user_id=${encodeURIComponent(userId)}`));
      if (!res.ok) throw new Error("load sessions failed");
      const data: SessionItem[] = await res.json();
      setSessions(data || []);
    } catch (err) {
      console.error("load sessions failed", err);
    } finally {
      setLoadingSessions(false);
    }
  }, [buildUrl, userId]);

  const deleteSession = useCallback(
    async (sessionId: string) => {
      try {
        const res = await fetch(buildUrl(`/sessions/${encodeURIComponent(sessionId)}?user_id=${encodeURIComponent(userId)}`), {
          method: "DELETE",
        });
        if (!res.ok) throw new Error("delete session failed");
        if (currentSessionId === sessionId) {
          setCurrentSessionId(null);
          setChatLog([]);
        }
        await loadSessions();
      } catch (err) {
        console.error("delete session failed", err);
      }
    },
    [buildUrl, currentSessionId, loadSessions, userId]
  );

  const loadSessionMessages = useCallback(
    async (sessionId: string) => {
      try {
        const res = await fetch(
          buildUrl(`/sessions/${encodeURIComponent(sessionId)}/messages?user_id=${encodeURIComponent(userId)}`)
        );
        if (!res.ok) throw new Error("load messages failed");
        const data: MessageRecord[] = await res.json();
        const mapped = data.map((m) => ({ from: m.role, text: m.content, ts: m.created_at }));
        setChatLog(mapped);
        setCurrentSessionId(sessionId);
      } catch (err) {
        console.error("load session messages failed", err);
      }
    },
    [buildUrl, userId]
  );

  useEffect(() => {
    loadSessions();
  }, [loadSessions]);

  const loadApiKeys = useCallback(async () => {
    setLoadingApiKeys(true);
    try {
      const res = await fetch(buildUrl("/api-keys"));
      if (!res.ok) throw new Error("load api keys failed");
      const data: ApiKey[] = await res.json();
      setApiKeys(data || []);
    } catch (err) {
      console.error("load api keys failed", err);
    } finally {
      setLoadingApiKeys(false);
    }
  }, [buildUrl]);

  const createApiKey = useCallback(async () => {
    try {
      const res = await fetch(buildUrl("/api-keys"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: newApiKeyName || null,
          description: newApiKeyDescription || null,
        }),
      });
      if (!res.ok) throw new Error("create api key failed");
      const data: ApiKey = await res.json();
      setNewlyCreatedKey(data.key || null);
      setNewApiKeyName("");
      setNewApiKeyDescription("");
      await loadApiKeys();
    } catch (err) {
      console.error("create api key failed", err);
      setSaveMessage("创建 API 密钥失败");
    }
  }, [buildUrl, newApiKeyName, newApiKeyDescription, loadApiKeys]);

  const deleteApiKey = useCallback(
    async (keyId: string) => {
      if (!confirm("确定要删除此 API 密钥吗？删除后将无法恢复。")) {
        return;
      }
      try {
        const res = await fetch(buildUrl(`/api-keys/${encodeURIComponent(keyId)}`), {
          method: "DELETE",
        });
        if (!res.ok) throw new Error("delete api key failed");
        await loadApiKeys();
        setSaveMessage("API 密钥已删除");
      } catch (err) {
        console.error("delete api key failed", err);
        setSaveMessage("删除 API 密钥失败");
      }
    },
    [buildUrl, loadApiKeys]
  );

  const copyApiKey = useCallback(async (key: string) => {
    try {
      await navigator.clipboard.writeText(key);
      setSaveMessage("API 密钥已复制到剪贴板");
    } catch (err) {
      console.error("copy failed", err);
      setSaveMessage("复制失败");
    }
  }, []);

  useEffect(() => {
    if (configTab === "api-keys") {
      loadApiKeys();
    }
  }, [configTab, loadApiKeys]);

  const saveConfig = async () => {
    const issues = validateConfig();
    setErrors(issues);
    if (issues.length > 0) return;

    setSaving(true);
    setSaveMessage(null);
    try {
      const res = await fetch(buildUrl("/config"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(config),
      });
      if (!res.ok) throw new Error("save failed");
      const data = await res.json();
        setConfig((prev) => ({
          ...prev,
          ...data,
          // 保留 mcp_servers 列表
          mcp_servers: data.mcp_servers ?? prev.mcp_servers ?? [],
          llm_api_key: data.llm_api_key ?? prev.llm_api_key ?? null,
          mem0_token: data.mem0_token ?? prev.mem0_token ?? null,
          mem0_org_id: data.mem0_org_id ?? prev.mem0_org_id ?? null,
          mem0_project_id: data.mem0_project_id ?? prev.mem0_project_id ?? null,
          commerce_mcp_url: data.commerce_mcp_url ?? prev.commerce_mcp_url ?? null,
          commerce_mcp_api_key: data.commerce_mcp_api_key ?? prev.commerce_mcp_api_key ?? null,
        }));
      setEffectiveApiBase(normalizeApiBase(data.api_base_path ?? config.api_base_path));
      setSaveMessage("配置已保存。");
      
      // MCP 服务器通过环境变量配置，不再从前端自动发现
    } catch (err) {
      console.error(err);
      setSaveMessage("保存失败，请查看控制台日志。");
    } finally {
      setSaving(false);
    }
  };

  const checkLlm = async () => {
    setLlmStatus({ status: "checking" });
    try {
      const res = await fetch(buildUrl("/health/llm"));
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const sample = data.sample ? `返回: ${data.sample}` : "";
      setLlmStatus({ status: "ok", message: `模型 ${data.model || ""} · ${sample}` });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "unknown";
      setLlmStatus({ status: "fail", message: msg });
    }
  };

  const checkLangfuse = async () => {
    setLangfuseStatus({ status: "checking" });
    try {
      const res = await fetch(buildUrl("/health/langfuse"));
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setLangfuseStatus({ status: "ok", message: `可达 (${data.status_code || ""})` });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "unknown";
      setLangfuseStatus({ status: "fail", message: msg });
    }
  };

  const checkMem0 = async () => {
    setMem0Status({ status: "checking" });
    try {
      const res = await fetch(buildUrl("/health/mem0"));
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setMem0Status({ status: "ok", message: `mem0 可达 (${data.status_code || ""})` });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "unknown";
      setMem0Status({ status: "fail", message: msg });
    }
  };

  const addMcpServer = () => {
    console.log("addMcpServer 被调用", { newMcpInput, currentServers: config.mcp_servers });
    const url = newMcpInput.trim();
    if (!url) {
      setSaveMessage("请输入 MCP 服务器 URL");
      return;
    }
    
    // 验证 URL 格式
    try {
      new URL(url);
    } catch {
      setSaveMessage("无效的 URL 格式，请输入完整的 URL（例如: http://localhost:8085/mcp/sse）");
      return;
    }
    
    // 检查是否已存在
    if (config.mcp_servers.includes(url)) {
      setSaveMessage("该 MCP 服务器已存在");
      return;
    }
    
    // 添加到列表
    const updatedServers = [...config.mcp_servers, url];
    console.log("更新服务器列表", { old: config.mcp_servers, new: updatedServers });
    setConfig({ ...config, mcp_servers: updatedServers });
    setNewMcpInput("");
    setSaveMessage(`✅ 已添加 MCP 服务器: ${url}（请点击下方"保存 MCP 配置"按钮保存到后端）`);
    
    // 自动测试新添加的服务器
    setTimeout(() => {
      testMcpServer(url).catch(() => {
        // 忽略测试错误
      });
    }, 100);
  };

  const removeMcpServer = (url: string) => {
    setConfig({ ...config, mcp_servers: config.mcp_servers.filter((u) => u !== url) });
    // 清理相关的状态
    setMcpStatus((prev) => {
      const next = { ...prev };
      delete next[url];
      return next;
    });
    setMcpTools((prev) => {
      const next = { ...prev };
      delete next[url];
      return next;
    });
  };

  const testMcpServer = async (url: string) => {
    setMcpStatus((prev) => ({ ...prev, [url]: { status: "checking" } }));
    try {
      const res = await fetch(`${buildUrl("mcp/health")}?mcp_url=${encodeURIComponent(url)}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
        throw new Error(errorData.detail || `HTTP ${res.status}`);
      }
      setMcpStatus((prev) => ({ ...prev, [url]: { status: "ok", message: "健康检查通过" } }));
    } catch (err) {
      const msg = err instanceof Error ? err.message : "unknown";
      setMcpStatus((prev) => ({ ...prev, [url]: { status: "fail", message: msg } }));
    }
  };

  const fetchMcpTools = async (url: string) => {
    setMcpStatus((prev) => ({ ...prev, [url]: { status: "checking", message: "获取工具列表中" } }));
    try {
      const res = await fetch(`${buildUrl("mcp/tools")}?mcp_url=${encodeURIComponent(url)}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
        throw new Error(errorData.detail || `HTTP ${res.status}`);
      }
      const data = await res.json();
      const rawTools = Array.isArray(data?.tools)
        ? data.tools
        : Array.isArray(data)
          ? data
          : [];
      const normalizedTools: McpToolInfo[] = rawTools.map((tool: unknown, index: number) => {
        if (typeof tool === "string") {
          return { name: tool };
        }
        if (tool && typeof tool === "object") {
          const obj = tool as Record<string, unknown>;
          return {
            name: typeof obj.name === "string" && obj.name.trim() ? obj.name : `工具 ${index + 1}`,
            description: typeof obj.description === "string" ? obj.description : undefined,
            inputSchema: typeof obj.inputSchema === "object" ? (obj.inputSchema as Record<string, unknown>) : undefined,
            metadata: typeof obj.metadata === "object" ? (obj.metadata as Record<string, unknown>) : undefined,
          };
        }
        return { name: `工具 ${index + 1}` };
      });
      setMcpTools((prev) => ({ ...prev, [url]: normalizedTools }));
      setMcpStatus((prev) => ({ ...prev, [url]: { status: "ok", message: `已发现 ${normalizedTools.length} 个工具` } }));
    } catch (err) {
      const msg = err instanceof Error ? err.message : "unknown";
      setMcpStatus((prev) => ({ ...prev, [url]: { status: "fail", message: msg } }));
    }
  };

  const renderStatusText = (detail: StatusDetail) => {
    if (detail.status === "idle") return null;
    const prefix = detail.status === "ok" ? "✅" : detail.status === "checking" ? "⏳" : "⚠️";
    return <div className={detail.status === "fail" ? "alert" : "note"}>{prefix} {detail.message || (detail.status === "ok" ? "检查通过" : "正在检查...")}</div>;
  };

  const renderConfigTab = () => {
    if (configTab === "entry") {
      return (
        <>
          <div className="form-grid">
            <div className="field">
              <label>默认 LLM 模型 *</label>
              <input
                value={config.default_llm_model}
                onChange={(e) => setConfig({ ...config, default_llm_model: e.target.value })}
                placeholder="例如 gpt-4o-mini"
              />
            </div>
            <div className="field">
              <label>LLM API 地址</label>
              <input
                value={config.llm_api_base || ""}
                onChange={(e) => setConfig({ ...config, llm_api_base: e.target.value || null })}
                placeholder="https://api.openai.com/v1"
              />
            </div>
            <div className="field">
              <label>LLM API Key *</label>
              <input
                value={config.llm_api_key || ""}
                onChange={(e) => setConfig({ ...config, llm_api_key: e.target.value || null })}
                placeholder="sk-..."
              />
            </div>
          </div>
          <div className="tab-actions">
            <button className="primary" onClick={saveConfig} disabled={saving}>
              {saving ? "保存中..." : "保存入口配置"}
            </button>
            <button className="ghost" onClick={checkLlm} disabled={llmStatus.status === "checking"}>
              {llmStatus.status === "checking" ? "检查中..." : "检查 LLM 直连"}
            </button>
          </div>
          {renderStatusText(llmStatus)}
        </>
      );
    }

    if (configTab === "observability") {
      return (
        <>
          <div className="form-grid">
            <div className="field">
              <label>Langfuse Host</label>
              <input
                value={config.langfuse_host || ""}
                onChange={(e) => setConfig({ ...config, langfuse_host: e.target.value || null })}
                placeholder="https://cloud.langfuse.com"
              />
            </div>
            <div className="field">
              <label>Langfuse Public Key</label>
              <input
                value={config.langfuse_public_key || ""}
                onChange={(e) => setConfig({ ...config, langfuse_public_key: e.target.value || null })}
                placeholder="lf_public_..."
              />
            </div>
            <div className="field">
              <label>Langfuse Secret Key</label>
              <input
                value={config.langfuse_secret_key || ""}
                onChange={(e) => setConfig({ ...config, langfuse_secret_key: e.target.value || null })}
                placeholder="lf_secret_..."
              />
            </div>
          </div>
          <div className="tab-actions">
            <button className="primary" onClick={saveConfig} disabled={saving}>
              {saving ? "保存中..." : "保存 Langfuse 配置"}
            </button>
            <button className="ghost" onClick={checkLangfuse} disabled={langfuseStatus.status === "checking"}>
              {langfuseStatus.status === "checking" ? "检查中..." : "检查 Langfuse"}
            </button>
          </div>
          {renderStatusText(langfuseStatus)}
        </>
      );
    }

    if (configTab === "memory") {
      return (
        <>
          <div className="form-grid">
            <div className="field">
              <label>mem0 地址</label>
              <input
                value={config.mem0_url || ""}
                onChange={(e) => setConfig({ ...config, mem0_url: e.target.value || null })}
                placeholder="http://localhost:8000"
              />
              <p className="hint">启用跨会话语义检索时填写。</p>
            </div>
            <div className="field">
              <label>mem0 Token</label>
              <input
                value={config.mem0_token || ""}
                onChange={(e) => setConfig({ ...config, mem0_token: e.target.value || null })}
                placeholder="mem0_xxx"
              />
              <p className="hint">使用真实 mem0 环境的访问令牌。</p>
            </div>
            <div className="field">
              <label>mem0 组织 ID（可选）</label>
              <input
                value={config.mem0_org_id || ""}
                onChange={(e) => setConfig({ ...config, mem0_org_id: e.target.value || null })}
                placeholder="org_xxx（留空使用默认值）"
              />
              <p className="hint">mem0 组织标识符。留空时 mem0 SDK 会使用默认组织。如果默认组织不存在，请填写正确的组织 ID。</p>
            </div>
            <div className="field">
              <label>mem0 项目 ID（可选）</label>
              <input
                value={config.mem0_project_id || ""}
                onChange={(e) => setConfig({ ...config, mem0_project_id: e.target.value || null })}
                placeholder="proj_xxx（留空使用默认值）"
              />
              <p className="hint">mem0 项目标识符。留空时 mem0 SDK 会使用默认项目。如果默认项目不存在，请填写正确的项目 ID。</p>
            </div>
          </div>
          <div className="tab-actions">
            <button className="primary" onClick={saveConfig} disabled={saving}>
              {saving ? "保存中..." : "保存记忆配置"}
            </button>
            <button className="ghost" onClick={checkMem0} disabled={mem0Status.status === "checking"}>
              {mem0Status.status === "checking" ? "检查中..." : "检查 mem0 联通"}
            </button>
          </div>
          {renderStatusText(mem0Status)}
        </>
      );
    }

    if (configTab === "api-keys") {
      return (
        <>
          <div className="field">
            <label>创建新的 API 密钥</label>
            <p className="hint">API 密钥用于外部系统调用 /ext/v1/chat 和 /ext/v1/chat/stream 接口</p>
          </div>
          <div className="form-grid">
            <div className="field">
              <label>名称（可选）</label>
              <input
                value={newApiKeyName}
                onChange={(e) => setNewApiKeyName(e.target.value)}
                placeholder="例如: 生产环境密钥"
              />
            </div>
            <div className="field">
              <label>描述（可选）</label>
              <input
                value={newApiKeyDescription}
                onChange={(e) => setNewApiKeyDescription(e.target.value)}
                placeholder="例如: 用于生产环境的 API 调用"
              />
            </div>
          </div>
          <div className="tab-actions">
            <button className="primary" onClick={createApiKey} disabled={loadingApiKeys}>
              {loadingApiKeys ? "创建中..." : "生成 API 密钥"}
            </button>
          </div>

          {newlyCreatedKey && (
            <div className="alert" style={{ marginTop: "1rem", padding: "1rem" }}>
              <div style={{ marginBottom: "0.5rem", fontWeight: "bold" }}>⚠️ 请立即复制并保存此 API 密钥</div>
              <div style={{ marginBottom: "0.5rem", fontFamily: "monospace", wordBreak: "break-all", background: "var(--bg-secondary)", padding: "0.5rem", borderRadius: "4px" }}>
                {newlyCreatedKey}
              </div>
              <button
                className="ghost"
                onClick={() => {
                  copyApiKey(newlyCreatedKey);
                }}
              >
                复制密钥
              </button>
              <button
                className="ghost"
                onClick={() => setNewlyCreatedKey(null)}
                style={{ marginLeft: "0.5rem" }}
              >
                已保存，关闭
              </button>
            </div>
          )}

          <div style={{ marginTop: "2rem" }}>
            <div className="field">
              <label>已创建的 API 密钥</label>
              <p className="hint">密钥创建后无法再次查看完整密钥，请妥善保管</p>
            </div>
            {loadingApiKeys ? (
              <div className="muted">加载中...</div>
            ) : apiKeys.length === 0 ? (
              <div className="note" style={{ padding: "1rem", textAlign: "center", color: "var(--muted)" }}>
                暂无 API 密钥
              </div>
            ) : (
              <div className="mcp-list">
                {apiKeys.map((key) => (
                  <div key={key.id} className="mcp-item">
                    <div className="mcp-head">
                      <div>
                        <p className="eyebrow">API 密钥</p>
                        <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                          <div style={{ fontWeight: "bold" }}>{key.name || "未命名密钥"}</div>
                          {key.description && <div className="muted" style={{ fontSize: "0.875rem" }}>{key.description}</div>}
                          <div className="muted" style={{ fontSize: "0.75rem", fontFamily: "monospace" }}>
                            {key.key ? key.key : `${key.id.substring(0, 8)}...`}
                          </div>
                          <div className="muted" style={{ fontSize: "0.75rem" }}>
                            创建于: {new Date(key.created_at).toLocaleString("zh-CN")}
                            {key.last_used_at && ` · 最后使用: ${new Date(key.last_used_at).toLocaleString("zh-CN")}`}
                          </div>
                        </div>
                      </div>
                      <div className="chip-row">
                        <span className={`pill ${key.is_active ? "pill-soft" : ""}`}>
                          {key.is_active ? "活跃" : "已停用"}
                        </span>
                        {key.key && (
                          <button
                            className="ghost"
                            onClick={() => copyApiKey(key.key!)}
                          >
                            复制
                          </button>
                        )}
                        <button
                          className="ghost"
                          onClick={() => deleteApiKey(key.id)}
                          style={{ color: "var(--error)" }}
                        >
                          删除
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      );
    }

    return (
        <>
        <div className="field inline">
          <div className="field">
            <label>商城 MCP 服务器配置</label>
            <p className="hint">配置商城专用的 MCP 服务器，用于加载商品和订单相关工具</p>
          </div>
        </div>

        <div className="form-grid">
          <div className="field">
            <label>商城 MCP 服务器 URL</label>
            <input
              value={config.commerce_mcp_url || ""}
              onChange={(e) => setConfig({ ...config, commerce_mcp_url: e.target.value || null })}
              placeholder="http://mall4j-admin:8085/mcp/sse"
            />
            <p className="hint">商城 MCP 服务器的 SSE 端点地址</p>
          </div>
          <div className="field">
            <label>商城 MCP API Key（可选）</label>
            <input
              type="password"
              value={config.commerce_mcp_api_key || ""}
              onChange={(e) => setConfig({ ...config, commerce_mcp_api_key: e.target.value || null })}
              placeholder="如果需要认证，请输入 API Key"
            />
            <p className="hint">商城 MCP 服务器的认证密钥（如果需要）</p>
          </div>
        </div>

        <div className="field inline" style={{ marginTop: "2rem" }}>
          <div className="field">
            <label>通用 MCP 服务器配置</label>
            <p className="hint">添加和管理其他 MCP 服务器（非商城专用）</p>
          </div>
        </div>

        {/* 添加新的 MCP 服务器 */}
        <div className="field inline" style={{ marginBottom: "1rem" }}>
          <div className="field" style={{ flex: 1 }}>
            <input
              type="text"
              value={newMcpInput}
              onChange={(e) => setNewMcpInput(e.target.value)}
              placeholder="输入 MCP 服务器 URL，例如: http://localhost:8085/mcp/sse"
              onKeyPress={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addMcpServer();
                }
              }}
            />
          </div>
          <button 
            className="ghost" 
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              console.log("添加 MCP 服务器按钮被点击", newMcpInput);
              addMcpServer();
            }} 
            disabled={!newMcpInput.trim()}
            type="button"
          >
            添加 MCP 服务器
          </button>
        </div>

        <div className="mcp-list">
          {/* 显示 MCP 服务器列表 (mcp_servers) */}
          {config.mcp_servers && config.mcp_servers.length > 0 && (
            <>
              {config.mcp_servers.map((mcpUrl) => (
                <div key={mcpUrl} className="mcp-item">
                  <div className="mcp-head">
                    <div>
                      <p className="eyebrow">MCP 服务器</p>
                      <div className="mcp-url">{mcpUrl}</div>
                    </div>
                    <div className="chip-row">
                      <button className="ghost" onClick={() => testMcpServer(mcpUrl)} disabled={mcpStatus[mcpUrl]?.status === "checking"}>
                        {mcpStatus[mcpUrl]?.status === "checking" ? "测试中..." : "健康检查"}
                      </button>
                      <button className="ghost" onClick={() => fetchMcpTools(mcpUrl)} disabled={mcpStatus[mcpUrl]?.status === "checking"}>
                        获取工具列表
                      </button>
                      <button className="ghost" onClick={() => removeMcpServer(mcpUrl)} style={{ color: "var(--error)" }}>
                        删除
                      </button>
                    </div>
                  </div>
                  {renderStatusText(mcpStatus[mcpUrl] || { status: "idle" })}
                  {mcpTools[mcpUrl] && mcpTools[mcpUrl].length > 0 && (
                    <div className="tool-list">
                      {mcpTools[mcpUrl].map((tool) => (
                        <div key={`${mcpUrl}-${tool.name}`} className="tool-item">
                          <div>
                            <strong>{tool.name || "未命名工具"}</strong>
                            {tool.description && <p className="muted">{tool.description}</p>}
                          </div>
                          <button className="ghost" onClick={() => testMcpServer(mcpUrl)} disabled={mcpStatus[mcpUrl]?.status === "checking"}>
                            测试
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </>
          )}

          {(!config.mcp_servers || config.mcp_servers.length === 0) && (
            <div className="note" style={{ padding: "1rem", textAlign: "center", color: "var(--muted)" }}>
              暂无 MCP 服务器，使用上方输入框添加
            </div>
          )}
        </div>

        <div className="tab-actions" style={{ marginTop: "1rem" }}>
          <button className="primary" onClick={saveConfig} disabled={saving}>
            {saving ? "保存中..." : "保存 MCP 配置"}
          </button>
        </div>
      </>
    );
  };

  const sendChat = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (streaming) return;
    const text = message.trim();
    if (!text) return;

    const userEntry = { from: "user" as const, text, ts: Date.now() };
    const assistantEntry = { from: "assistant" as const, text: "", ts: Date.now() };
    setChatLog((prev) => [...prev, userEntry, assistantEntry]);
    setMessage("");
    setStreaming(true);

    try {
      console.log("[chat] sending", { text });
      const traceId = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
      const res = await fetch(buildUrl("/chat/stream"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_id: userId,
          session_id: currentSessionId,
          message: text,
          memory_enabled: memoryEnabled,
          trace_id: traceId,
        }),
      });
      const sessionFromHeader = res.headers.get("x-session-id");
      if (sessionFromHeader) setCurrentSessionId(sessionFromHeader);
      console.log("[chat] response", res.status, res.statusText, res.headers.get("content-type"));
      if (!res.ok) throw new Error(`请求失败: ${res.status}`);
      if (!res.body) throw new Error("no body");
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let assistantText = "";

      const updateAssistant = (value: string) => {
        setChatLog((prev) => {
          const next = [...prev];
          const idx = next.findLastIndex((item) => item.from === "assistant");
          if (idx >= 0) next[idx] = { ...next[idx], text: value.trim() };
          return next;
        });
      };

      const extractContent = (chunk: any): string => {
        if (!chunk) return "";
        // OpenAI/DeepSeek style: delta.content as string
        if (typeof chunk === "string") return chunk;
        if (typeof chunk.content === "string") return chunk.content;
        if (Array.isArray(chunk.content)) {
          return chunk.content
            .map((c: any) => {
              if (typeof c === "string") return c;
              if (c && typeof c.text === "string") return c.text;
              return "";
            })
            .join("");
        }
        return "";
      };

      const processPayload = (dataText: string, eventType?: string) => {
        const trimmedData = dataText.trim();
        if (!trimmedData) return false;
        
        // 如果是 session 事件，只提取 session_id，不显示
        if (eventType === "session") {
          // 检查是否是 UUID 格式的 session_id
          const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
          if (uuidPattern.test(trimmedData)) {
            setCurrentSessionId(trimmedData);
            return false; // 不显示，继续处理
          }
          // 如果不是 UUID，也可能是 JSON 格式的 session_id
          try {
            const parsed = JSON.parse(trimmedData);
            if (parsed.session_id) {
              setCurrentSessionId(parsed.session_id);
              return false;
            }
          } catch (err) {
            // 忽略解析错误
          }
          // session 事件的数据不应该显示
          return false;
        }
        
        if (trimmedData === "[DONE]") {
          updateAssistant(assistantText);
          buffer = "";
          return true; // signal finished
        }
        
        // 检查是否是 UUID 格式（可能是 session_id）
        const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
        if (uuidPattern.test(trimmedData)) {
          // 可能是 session_id，设置但不显示
          setCurrentSessionId(trimmedData);
          return false;
        }
        
        let payload: any = undefined;
        try {
          payload = JSON.parse(trimmedData);
        } catch (err) {
          payload = undefined;
        }

        if (payload && typeof payload === "object") {
          if (payload.session_id) {
            setCurrentSessionId(payload.session_id);
            // session_id 不应该显示在聊天记录中
            return false;
          }
          if (payload.error || payload.message) {
            const msg = payload.error || payload.message;
            setChatLog((prev) => [...prev, { from: "system", text: `对话出错: ${msg}`, ts: Date.now() }]);
            buffer = "";
            return true;
          }
          if (Array.isArray(payload.choices)) {
            for (const choice of payload.choices) {
              const delta = choice?.delta;
              const chunkText = extractContent(delta) || extractContent(choice?.message);
              if (chunkText) {
                assistantText += chunkText;
                updateAssistant(assistantText);
              }
              const finish = choice?.finish_reason;
              if (finish && finish !== "none") {
                updateAssistant(assistantText);
                return true;
              }
            }
          }
          return false;
        }

        // fallback: treat as plain text chunk
        assistantText += `${trimmedData}`;
        updateAssistant(assistantText);
        return false;
      };

      const processDataSegments = (rawData: string, eventType?: string) => {
        const parts = rawData.split(/\s*data:\s*/).filter(Boolean);
        for (const part of parts) {
          const finished = processPayload(part, eventType);
          if (finished) return true;
        }
        return false;
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        console.log("[chat] chunk", value?.length ?? 0);
        const decoded = decoder.decode(value, { stream: true });
        console.log("[chat] decoded", JSON.stringify(decoded));
        buffer += decoded;
        const parts = buffer.split(/(?:\r?\n){2,}/);
        buffer = parts.pop() || "";
        console.log("[chat] parts", parts.length, "buffer tail", JSON.stringify(buffer));

        for (const part of parts) {
          const trimmed = part.trim();
          if (!trimmed) continue;

          const lines = trimmed.split(/\r?\n/);
          let currentEventType: string | undefined = undefined;
          for (const rawLine of lines) {
            const line = rawLine.trim();
            if (!line) continue;
            if (line.startsWith("event:")) {
              currentEventType = line.replace("event:", "").trim();
              continue;
            }
            if (line.startsWith("data:")) {
              const dataText = line.replace("data:", "").trim();
              console.log("[chat] data", dataText.slice(0, 200), "event:", currentEventType);
              const finished = processDataSegments(dataText, currentEventType);
              if (finished) break;
              // 处理完一个事件后重置 eventType
              currentEventType = undefined;
            }
          }
        }
      }

      if (buffer.trim()) {
        console.log("[chat] final buffer", JSON.stringify(buffer));
        const parts = buffer.split(/(?:\r?\n){2,}/);
        for (const part of parts) {
          const trimmed = part.trim();
          if (!trimmed) continue;

          const lines = trimmed.split(/\r?\n/);
          let currentEventType: string | undefined = undefined;
          for (const rawLine of lines) {
            const line = rawLine.trim();
            if (!line) continue;
            if (line.startsWith("event:")) {
              currentEventType = line.replace("event:", "").trim();
              continue;
            }
            if (line.startsWith("data:")) {
              const dataText = line.replace("data:", "").trim();
              console.log("[chat] final data", dataText.slice(0, 200), "event:", currentEventType);
              processDataSegments(dataText, currentEventType);
              // 处理完一个事件后重置 eventType
              currentEventType = undefined;
            }
          }
        }
      }
      await loadSessions();
    } catch (err) {
      console.error("chat failed", err);
      setChatLog((prev) => [...prev, { from: "system", text: "请求失败，请检查后端或网络。", ts: Date.now() }]);
    } finally {
      setStreaming(false);
    }
  };

  const lastAssistantIndex = (() => {
    for (let i = chatLog.length - 1; i >= 0; i -= 1) {
      if (chatLog[i].from === "assistant") return i;
    }
    return -1;
  })();

  return (
    <div className="ds-page">
      <aside className="ds-sidebar">
        <div className="ds-sidebar-top">
          <div className="ds-brand-row">
            <span className="ds-wordmark">Chat UI</span>
          </div>
          <button
            className="ds-new-chat"
            type="button"
          onClick={async () => {
            try {
              const res = await fetch(buildUrl("/sessions"), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ user_id: userId, memory_enabled: memoryEnabled }),
              });
              if (!res.ok) throw new Error("create session failed");
              const data: SessionItem = await res.json();
              setCurrentSessionId(data.id);
              setChatLog([]);
                await loadSessions();
              } catch (err) {
                console.error(err);
              }
            }}
          >
            <span className="ds-plus">＋</span>
            New chat
          </button>

          <div className="ds-history">
            <div className="ds-history-block">
              <div className="ds-history-title">历史会话</div>
              {loadingSessions ? (
                <div className="muted">加载中...</div>
              ) : sessions.length === 0 ? (
                <div className="muted">暂无会话</div>
              ) : (
                <div className="ds-history-list">
                  {sessions.map((s) => (
                    <div
                      key={s.id}
                      className={`ds-history-item ${s.id === currentSessionId ? "active" : ""}`}
                    >
                      <div className="ds-history-row" onClick={() => loadSessionMessages(s.id)}>
                        <div className="ds-history-text">
                          <div className="ds-history-item-title">{s.title || s.summary || "新会话"}</div>
                          {(s.summary || s.title) && (
                            <div className="ds-history-item-sub">{(s.summary || s.title || "").slice(0, 80)}</div>
                          )}
                        </div>
                        <button
                          className="ghost ds-history-delete"
                          onClick={(e) => {
                            e.stopPropagation();
                            deleteSession(s.id);
                          }}
                        >
                          删除
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="ds-sidebar-footer">
          <button type="button" className="ds-settings" onClick={() => setSettingsOpen(true)}>
            <GearIcon />
            设置
          </button>
        </div>
      </aside>

      <main className="ds-main">
        {chatLog.length === 0 ? (
          <div className="ds-empty">
            <h1 className="ds-hero-title">需要什么帮助？</h1>
            <form className="ds-chat-box hero" onSubmit={sendChat}>
              <input
                className="ds-input"
                placeholder="输入你的问题，系统将自动路由到对应 Agent"
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    sendChat();
                  }
                }}
              />

              <button type="submit" className="ds-send-btn" aria-label="发送" disabled={streaming}>
                <SendIcon />
              </button>

              <div className="ds-card-glow" aria-hidden />
            </form>
            <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8 }}>
              <label className="ds-toggle" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <input
                  type="checkbox"
                  checked={memoryEnabled}
                  onChange={(e) => setMemoryEnabled(e.target.checked)}
                />
                <span>开启记忆</span>
              </label>
            </div>
          </div>
        ) : (
          <div className="ds-chat-area">
            <div className="ds-chat-log">
              {chatLog.map((entry, idx) => (
                <div key={idx} className={`ds-bubble-row ${entry.from}`}>
                  <div className="ds-bubble">
                    <div className="ds-bubble-head">
                      <span className="ds-bubble-label">{entry.from === "user" ? "用户" : entry.from === "assistant" ? "助手" : "系统"}</span>
                      <span className="ds-bubble-time">{new Date(entry.ts).toLocaleTimeString()}</span>
                    </div>
                    <div className="ds-bubble-text">
                      {(() => {
                        const content = entry.text || (streaming && entry.from === "assistant" && idx === lastAssistantIndex ? "正在生成..." : "");
                        if (!content) return <span className="muted">(空)</span>;
                        if (entry.from === "assistant" || entry.from === "system") {
                          return (
                            <div className="ds-markdown">
                              <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
                            </div>
                          );
                        }
                        return <span className="ds-plain-text">{content}</span>;
                      })()}
                    </div>
                  </div>
                </div>
              ))}
            </div>

            <form className="ds-chat-box" onSubmit={sendChat}>
              <input
                className="ds-input"
                placeholder="输入你的问题，系统将自动路由到对应 Agent"
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    sendChat();
                  }
                }}
              />

              <button type="submit" className="ds-send-btn" aria-label="发送" disabled={streaming}>
                <SendIcon />
              </button>

              <div className="ds-card-glow" aria-hidden />
            </form>
            <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8 }}>
              <label className="ds-toggle" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <input
                  type="checkbox"
                  checked={memoryEnabled}
                  onChange={(e) => setMemoryEnabled(e.target.checked)}
                />
                <span>开启记忆</span>
              </label>
            </div>
          </div>
        )}
      </main>

      {settingsOpen && (
        <div className="ds-modal" role="dialog" aria-modal="true">
          <div className="ds-modal-backdrop" onClick={() => setSettingsOpen(false)} />
          <div className="ds-modal-card">
            <div className="ds-modal-head">
              <div>
                <p className="eyebrow">偏好设置</p>
                <h2>LLM / Langfuse / mem0 / MCP 配置</h2>
              </div>
              <div className="chip-row">
                <span className="pill pill-soft">API {effectiveApiBase}</span>
                <button className="ghost" onClick={() => setSettingsOpen(false)}>
                  关闭
                </button>
              </div>
            </div>

            <div className="settings-layout">
              <div className="settings-tabs">
                {configTabs.map((tab) => (
                  <button
                    key={tab.key}
                    className={`tab ${configTab === tab.key ? "active" : ""}`}
                    onClick={() => setConfigTab(tab.key)}
                  >
                    <div>{tab.label}</div>
                    <span className="tab-hint">{tab.hint}</span>
                  </button>
                ))}
              </div>

              <div className="settings-content">
                {errors.length > 0 && (
                  <div className="alert">
                    {errors.map((err) => (
                      <div key={err}>{err}</div>
                    ))}
                  </div>
                )}

                {saveMessage && <div className="note">{saveMessage}</div>}

                {loadingConfig ? <div className="muted">加载配置中...</div> : renderConfigTab()}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default App;
