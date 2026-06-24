// webui-frontend/src/pages/Settings/configTransform.ts
/**
 * 配置值类型转换与记忆权重复合字段拆分/合并。
 *
 * 后端将记忆排序权重存储为 5 个独立字段，前端将其合并为 2 个复合组件
 * （MemoryRankWeights + RoleBonusSlider）展示。
 * 提交时再反解回原始 5 个字段写入后端。
 */

import type { ConfigMap, ConfigSection } from '../../types';

export const INT_LIST_FIELDS = [
  'admin_ids',
  'allowed_group_ids',
  'allowed_friend_ids',
  'rag_multi_recall_topk_list',
  'blacklist_user_ids',
];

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

  // 处理整数列表字段
  for (const key of Object.keys(result)) {
    if (INT_LIST_FIELDS.includes(key) && Array.isArray(result[key])) {
      result[key] = result[key].map((v: any) => {
        const num = Number(v);
        return isNaN(num) ? v : num;
      });
    }

    const meta = configMap[key];
    if (meta && meta.type === 'bool' && (result[key] === 'true' || result[key] === 'false')) {
      result[key] = result[key] === 'true';
    }
  }

  return result;
};