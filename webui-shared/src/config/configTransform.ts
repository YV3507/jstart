// webui-shared/src/config/configTransform.ts
/**
 * 配置值类型转换与记忆权重复合字段拆分/合并。
 *
 * 后端将记忆排序权重存储为 5 个独立字段，前端将其合并为 2 个复合组件
 * （MemoryRankWeights + RoleBonusSlider）展示。
 * 提交时再反解回原始 5 个字段写入后端。
 */

import type { ConfigMap, ConfigSection } from '../types';

/**
 * 含用户/群 ID 的列表字段。
 *
 * 这些 ID 不一定是纯数字：QQ 官方 bot 的群 openid / 用户 openid 是字母数字长串
 * （如 A1B2C3...），微信侧还有命名空间形式（qqbot:g:<openid>）。
 * 因此这一组绝不能按 Number() 过滤或转换，否则长串 ID 会在保存时被静默丢弃。
 */
export const ID_LIST_FIELDS = [
  'admin_ids',
  'allowed_group_ids',
  'allowed_friend_ids',
  'blacklist_user_ids',
];

/** 纯数字列表字段（如多路召回 topk），非数字项应被拒绝 */
export const INT_LIST_FIELDS = ['rag_multi_recall_topk_list'];

/** ID 列表规范化结果 */
export interface SanitizeIdListResult {
  /** 去首尾空白、去空项、去重后的字符串数组 */
  values: string[];
  /** 无法接受的原始项（含空白或逗号） */
  invalid: string[];
}

/**
 * 规范化 ID 列表：去除首尾空白与空项，按字符串去重。
 *
 * 含空白或逗号的项视为非法并放入 invalid，交由调用方提示用户——
 * 静默丢弃会让用户以为已经添加成功（历史 bug：QQ 官方 bot 长群号被过滤后无法添加）。
 */
export function sanitizeIdList(values: readonly unknown[]): SanitizeIdListResult {
  const result: string[] = [];
  const seen = new Set<string>();
  const invalid: string[] = [];
  for (const raw of values) {
    if (raw === null || raw === undefined) continue;
    const text = String(raw).trim();
    if (!text) continue;
    if (/[\s,]/.test(text)) {
      invalid.push(text);
      continue;
    }
    if (seen.has(text)) continue;
    seen.add(text);
    result.push(text);
  }
  return { values: result, invalid };
}

/** 5 个后端原始记忆排序字段——前端合并为 2 个复合组件，不应单独渲染 */
export const RAW_MEMORY_WEIGHT_FIELDS = [
  'memory_rank_weight_sim',
  'memory_rank_weight_time',
  'memory_rank_weight_importance',
  'memory_rank_weight_access',
  'memory_rank_role_bonus',
];

/** 前端复合字段名 */
const COMPOSITE_WEIGHT_FIELDS = ['memory_rank_weights', 'memory_role_bonus'];

/**
 * 将后端 5 个独立字段合并为 2 个前端复合字段，并从 configMap 中移除原始字段。
 * 在 sections 中，将 card.fields 里的 5 个原始名替换为 2 个复合名。
 */
export function patchMemoryWeightFields(sections: ConfigSection[], configMap: ConfigMap): void {
  const requiredKeys = [
    'memory_rank_weight_sim',
    'memory_rank_weight_time',
    'memory_rank_weight_importance',
    'memory_rank_weight_access',
    'memory_rank_role_bonus',
  ];
  if (!requiredKeys.every(k => configMap[k] != null)) return;

  configMap['memory_rank_weights'] = {
    value: {
      sim: configMap.memory_rank_weight_sim.value,
      time: configMap.memory_rank_weight_time.value,
      importance: configMap.memory_rank_weight_importance.value,
      access: configMap.memory_rank_weight_access.value,
    },
    default: null,
    type: 'object',
    visibility: configMap.memory_rank_weight_sim.visibility,
    label: '记忆排序权重',
  };

  configMap['memory_role_bonus'] = {
    value: configMap.memory_rank_role_bonus.value,
    default: configMap.memory_rank_role_bonus.default,
    type: 'float',
    visibility: configMap.memory_rank_role_bonus.visibility,
    label: '助手回复额外加分',
  };

  for (const key of RAW_MEMORY_WEIGHT_FIELDS) {
    delete configMap[key];
  }

  for (const section of sections) {
    for (const card of section.cards) {
      const hasRawWeight = card.fields.some(f => RAW_MEMORY_WEIGHT_FIELDS.includes(f));
      if (hasRawWeight) {
        card.fields = card.fields
          .filter(f => !RAW_MEMORY_WEIGHT_FIELDS.includes(f))
          .concat(COMPOSITE_WEIGHT_FIELDS);
      }
    }
  }
}

export const transformConfigValues = (
  diff: Record<string, any>,
  configMap: ConfigMap
): Record<string, any> => {
  const result = { ...diff };

  // 如果存在 memory_rank_weights（四个权重的对象），则映射到四个后端字段
  if (result.memory_rank_weights && typeof result.memory_rank_weights === 'object') {
    const weights = result.memory_rank_weights;
    if ('sim' in weights) result.memory_rank_weight_sim = weights.sim;
    if ('time' in weights) result.memory_rank_weight_time = weights.time;
    if ('importance' in weights) result.memory_rank_weight_importance = weights.importance;
    if ('access' in weights) result.memory_rank_weight_access = weights.access;
    delete result.memory_rank_weights;
  }

  // 如果存在 memory_role_bonus，直接映射
  if (result.memory_role_bonus !== undefined) {
    result.memory_rank_role_bonus = result.memory_role_bonus;
    delete result.memory_role_bonus;
  }

  // 列表字段：ID 列表去空白（ID 可能是 alnum 长串），纯数字列表才做 Number 转换
  for (const key of Object.keys(result)) {
    if (ID_LIST_FIELDS.includes(key) && Array.isArray(result[key])) {
      result[key] = sanitizeIdList(result[key]).values;
    } else if (INT_LIST_FIELDS.includes(key) && Array.isArray(result[key])) {
      result[key] = result[key].map((v: any) => {
        const num = Number(v);
        return Number.isFinite(num) ? num : v;
      });
    }

    const meta = configMap[key];
    if (meta && meta.type === 'bool' && (result[key] === 'true' || result[key] === 'false')) {
      result[key] = result[key] === 'true';
    }
  }

  return result;
};