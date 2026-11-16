// webui-frontend/src/types/index.ts
/**
 * 全局类型定义：系统状态、表情包、配置项、连接测试联合类型（含错误变体）
 */

/** 后端 /status/ 返回的 CPU 信息 */
export interface CpuInfo {
  model: string;
  cores: number;
  physical_cores: number;
  max_freq_mhz: number;
  current_freq_mhz: number;
  percent: number;
}

/** 后端 /status/ 返回的内存信息 */
export interface MemoryInfo {
  total_gb: number;
  used_gb: number;
  available_gb: number;
  percent: number;
}

/** 外部服务熔断器状态 */
export interface ExternalServiceState {
  state: 'closed' | 'open' | 'half_open';
  total_failures: number;
  total_successes: number;
}

/** 记忆系统详细信息（来自 GET /api/status/ 的 memory_records） */
export interface MemoryRecords {
  backend: 'file' | 'chromadb';
  total_indexed: number;
  fts5_db_size_mb: number;
  entity_count: number;
  relation_count: number;
  recent_facts_buffered: number;
  narrative_summary_enabled: boolean;
  entity_extraction_enabled: boolean;
  enhanced_search_enabled: boolean;
  rerank_enabled: boolean;
  query_rewrite_enabled: boolean;
  auto_backup_enabled: boolean;
}

/** 单个协议连接状态（/status/ 的 protocols 元素） */
export interface ProtocolStatus {
  key: string;
  label: string;
  enabled: boolean;
  online: boolean;
  self_id?: string | null;
  detail?: Record<string, unknown>;
}

/** 后端 /status/ 返回的整体状态 */
export interface SystemStatus {
  bot_online: boolean;
  self_id: string;
  protocols?: ProtocolStatus[];
  uptime: number;
  cpu: CpuInfo;
  memory: MemoryInfo;
  memory_records: MemoryRecords | null;
  admin_ids: string[];
  llm_model: string;
  external_services: Record<string, ExternalServiceState>;
  logs: string[];
}

/** 表情包管理相关类型 */
export interface MemeItem {
  id: number;
  file_path: string;
  tags: string[];
  usage_count?: number;
}

export interface MemeListResponse {
  items: MemeItem[];
  total: number;
  page: number;
  page_size: number;
}

/** 配置页面卡片定义（来自后端 sections[].cards[]） */
export interface ConfigCardDef {
  key: string;
  label: string;
  fields: string[];
}

/** 配置页面 Tab 定义（来自后端 sections[]） */
export interface ConfigSection {
  key: string;
  label: string;
  icon: string;
  cards: ConfigCardDef[];
}

/** 单个配置项的元数据（来自 GET /api/config 的 items） */
export interface ConfigItem {
  value: any;
  default: any;
  type: string;          // 'str', 'int', 'bool', 'list', 'set' 等
  /** 可见性：read_write(可读写) / write_only(仅写:API Key) / read_only(只读:需重启) / hidden(不可读不可写) */
  visibility: 'read_write' | 'write_only' | 'read_only' | 'hidden';
  /** 字段显示标签（由后端 get_field_label() 生成） */
  label: string;
  /** 此字段是否需要重启才能生效（与 visibility 正交） */
  needs_restart?: boolean;
  /**
   * 来源选择器类型（由 FIELD_META.picker 透出）：
   * - 'user' / 'group'：QQ / OneBot / 官方 QQ Bot / 微信的用户 / 群 ID 列表
   * - 空值：不提供「从最近消息添加」入口
   */
  picker?: 'user' | 'group' | string | null;
}

/** GET /api/config 完整响应 */
export interface ConfigResponse {
  sections: ConfigSection[];
  items: Record<string, ConfigItem>;
}

/** 后端返回的配置字段字典 */
export type ConfigMap = Record<string, ConfigItem>;

export * from './peers';

/** API Key 更新响应 */
export interface ApiKeyUpdateResponse {
  message: string;
  updated_fields: string[];
  warnings: string[];
}

// ===== 测试接口类型 =====
export interface LLMTestResponse {
  model: string;
  response: string;
  latency_ms: number;
  tokens: {
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
  };
}

export interface EmbeddingTestResponse {
  model: string;
  dimensions: number;
  latency_ms: number;
  sample: number[];
}

export interface RerankTestResponse {
  model: string;
  latency_ms: number;
  results: { index: number; relevance_score: number }[];
}

export interface ProxyTestResponse {
  status_code: number;
  headers: Record<string, string>;
  body: string;
  latency_ms: number;
}

/**
 * 连接测试结果联合类型
 * - 成功时：data 为具体响应对象，error 不存在
 * - 失败时：data 为 null，error 为错误描述
 */
export type TestResult =
  | { type: 'llm'; data: LLMTestResponse }
  | { type: 'llm'; data: null; error: string }
  | { type: 'embedding'; data: EmbeddingTestResponse }
  | { type: 'embedding'; data: null; error: string }
  | { type: 'rerank'; data: RerankTestResponse }
  | { type: 'rerank'; data: null; error: string }
  | { type: 'proxy'; data: ProxyTestResponse }
  | { type: 'proxy'; data: null; error: string }
  | { type: 'baidu'; data: ProxyTestResponse }
  | { type: 'baidu'; data: null; error: string }
  | { type: 'iqs'; data: ProxyTestResponse }
  | { type: 'iqs'; data: null; error: string };

// ===== 记忆管理相关类型 =====

/** 会话信息 */
export interface ConversationInfo {
  conversation_id: string;
  count: number;
  latest_ts: number;
}

/** 单条记忆 */
export interface MemoryItem {
  id: string;
  content: string;
  metadata: {
    conversation_id: string;
    role: 'user' | 'assistant' | 'summary';
    type: string;
    timestamp: number;
    importance: number;
    access_count: number;
    last_access: number;
    content_preview: string;
    user_id?: number;
    user_name?: string;
  };
}

/** 分页记忆列表响应 */
export interface MemoryListResponse {
  items: MemoryItem[];
  total: number;
  page: number;
  page_size: number;
}

/* ── Agent 运行观测（/agent/stats）────────────────────────────── */

/** 窗口内 Agent 运行总量与结果分布 */
export interface AgentTotals {
  runs: number;
  replied: number;
  silent: number;
  errors: number;
  fallbacks: number;
  llm_calls: number;
  llm_errors: number;
  tool_calls: number;
  reply_sent: number;
  reply_audit_blocked: number;
  reply_send_failed: number;
  conversations: number;
}

/** 运行 / LLM 调用耗时（毫秒） */
export interface AgentLatency {
  run_avg: number;
  run_p50: number;
  run_p95: number;
  llm_avg: number;
  llm_p95: number;
}

/** token 用量（llm usage 累计） */
export interface AgentTokens {
  prompt: number;
  completion: number;
  total: number;
  avg_per_run: number;
}

/** 工具调用次数与失败次数 */
export interface AgentToolUsage {
  name: string;
  count: number;
  failures: number;
}

/** 会话维度聚合 */
export interface AgentConversation {
  conversation_id: string;
  platform: string;
  user: string;
  runs: number;
  replies: number;
  silent: number;
  fallbacks: number;
  last_ts: string | null;
  last_text: string;
}

/** 时间分桶点（趋势柱状图） */
export interface AgentHourlyPoint {
  start: string;
  sessions: number;
  replies: number;
  llm_calls: number;
}

/** 单次运行摘要（最近会话列表） */
export interface AgentRunSummary {
  trace_id: string;
  ts: string;
  conversation_id: string;
  platform: string;
  user: string;
  status: string;
  duration_ms: number | null;
  llm_calls: number;
  tool_calls: number;
  fallback: boolean;
  text: string;
}

/** 后端 /agent/stats 返回的观测面板数据 */
export interface AgentStats {
  generated_at: string;
  last_event_ts: string | null;
  window_minutes: number;
  log_available?: boolean;
  log_path?: string;
  totals: AgentTotals;
  latency_ms: AgentLatency;
  tokens: AgentTokens;
  tools: AgentToolUsage[];
  conversations: AgentConversation[];
  hourly: AgentHourlyPoint[];
  recent: AgentRunSummary[];
}