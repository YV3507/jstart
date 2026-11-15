// webui-shared/src/types/peers.ts
/**
 * 「最近消息来源」相关类型（与后端 webui/api/peers.py 对齐）。
 */

/** 单个来源记录 */
export interface PeerItem {
  /** 完整命名空间 ID，如 qqbot:u:xxxx / qqbot:g:xxxx / wechat:u:wxid */
  id: string;
  /** 去掉平台前缀后的原始 ID */
  raw_id: string;
  /** 平台：qq / qqbot / wechat */
  platform: string;
  /** user 或 group */
  kind: 'user' | 'group';
  /** 平台昵称（官方 QQ Bot 仅群内可用） */
  name?: string | null;
  /** 本地别名（管理员在 WebUI 中设置） */
  alias?: string | null;
  /** 若该用户是在群内被记录，这里是所属群 ID */
  group_id?: string | null;
  /** 首次/最近出现时间（Unix 秒） */
  first_seen: number;
  last_seen: number;
  /** 累计出现次数 */
  count: number;
  /** 已存在于哪些配置列表（字段名） */
  configured_in: string[];
}

/** GET /peers/ 响应 */
export interface PeerListResponse {
  items: PeerItem[];
  stats: Record<string, unknown>;
}

/** 从记忆库导入结果 */
export interface PeerImportResponse {
  added: number;
  total: number;
}
