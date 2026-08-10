// webui-frontend/src/hooks/useConfig.ts
/**
 * 配置页数据钩子（事务化保存）
 * - 借鉴 NapCat use-config.ts 的"快照回滚"思路：
 *   fetchConfig 成功即记录全量快照；保存失败可 rollback 恢复表单与变更标记
 * - 函数式 setActiveTab 避免依赖导致重复拉取覆盖未保存编辑
 * - 状态与动作分离：钩子只负责数据 + 保存骨架，提示语由调用方（Settings）处理
 */

import { useCallback, useRef, useState } from 'react';
import type { FormInstance } from 'antd';
import { getConfigs, updateConfigs } from '@shared/services/config';
import type { ConfigMap, ConfigSection } from '@shared/types';
import { patchMemoryWeightFields } from '@shared/config/configTransform';

interface UseConfigOptions {
  form: FormInstance;
}

export function useConfig({ form }: UseConfigOptions) {
  const [configMap, setConfigMap] = useState<ConfigMap | null>(null);
  const [sections, setSections] = useState<ConfigSection[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [activeTab, setActiveTab] = useState<string>('');
  const [changedKeys, setChangedKeys] = useState<Set<string>>(new Set());
  // 最近一次成功加载/保存的全量快照，用于保存失败回滚
  const savedSnapshot = useRef<Record<string, any> | null>(null);

  /** 拉取配置并记录快照；调用方需在 catch 中提示错误 */
  const fetchConfig = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getConfigs();
      patchMemoryWeightFields(data.sections, data.items);
      setConfigMap(data.items);
      setSections(data.sections);
      if (data.sections.length > 0) {
        // 函数式更新：仅在尚未设置默认 Tab 时赋值
        setActiveTab((prev) => prev || data.sections[0].key);
      }
      const initial: Record<string, any> = {};
      for (const [key, meta] of Object.entries(data.items)) {
        initial[key] = meta.value;
      }
      savedSnapshot.current = initial;
      form.setFieldsValue(initial);
      setChangedKeys(new Set());
    } finally {
      setLoading(false);
    }
  }, [form]);

  /**
   * 事务化保存：成功后重新拉取刷新快照并返回响应，失败抛出（由调用方回滚 + 提示）。
   * 注意：保存成功后刷新快照若失败，不视为保存失败——避免调用方误回滚到旧快照，
   * 导致表单与后端不一致（后端已保存新值）。
   * @param transformedDiff 已转换类型的变更键值对（由调用方按 changedKeys 计算）
   */
  const saveConfig = useCallback(
    async (transformedDiff: Record<string, any>) => {
      setSaving(true);
      try {
        const res = await updateConfigs(transformedDiff);
        try {
          await fetchConfig();
        } catch {
          // 刷新失败仅影响本地快照，下次手动刷新即可同步
        }
        return res;
      } finally {
        setSaving(false);
      }
    },
    [fetchConfig],
  );

  /** 保存失败回滚：恢复最近快照，清空变更标记 */
  const rollback = useCallback(() => {
    if (!savedSnapshot.current) return;
    form.setFieldsValue(savedSnapshot.current);
    setChangedKeys(new Set());
  }, [form]);

  return {
    configMap,
    sections,
    loading,
    saving,
    activeTab,
    setActiveTab,
    changedKeys,
    setChangedKeys,
    fetchConfig,
    saveConfig,
    rollback,
  };
}

export type UseConfigReturn = ReturnType<typeof useConfig>;
