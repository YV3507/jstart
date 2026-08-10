// webui-mobile/src/pages/Settings/fieldRenderer.tsx
/**
 * 移动端配置字段动态渲染器。
 * 根据字段类型分发到对应的 antd-mobile 控件组件。
 */

import React from 'react';
import type { ConfigItem } from '@shared/types';
import { FIELD_OPTIONS } from '@shared/config/fieldConfig';
import {
  BoolField,
  NumberField,
  SelectField,
  ListField,
  LongTextField,
  InputField,
  MultiTopKField,
  MemoryRankWeightsField,
  RoleBonusSliderField,
} from './fields';

interface FieldRendererProps {
  field: string;
  meta: ConfigItem;
}

/** 长文本字段 */
const longTextFields = [
  'system_prompt',
  'unified_routing_prompt_template',
  'context_security_scan_prompt',
  'memory_summary_prompt',
  'short_term_memory_summary_prompt',
  'file_memory_query_rewrite_prompt',
  'memory_narrative_summary_prompt',
  'memory_entity_extraction_prompt',
];

const FieldRenderer: React.FC<FieldRendererProps> = ({ field, meta }) => {
  // 特殊复合字段
  if (field === 'memory_rank_weights') {
    return <MemoryRankWeightsField field={field} meta={meta} />;
  }
  if (field === 'memory_role_bonus') {
    return <RoleBonusSliderField field={field} meta={meta} />;
  }
  if (field === 'rag_multi_recall_topk_list') {
    return <MultiTopKField field={field} meta={meta} />;
  }

  // 根据类型分发
  if (meta.type === 'bool') {
    return <BoolField field={field} meta={meta} />;
  }
  if (meta.type === 'int' || meta.type === 'float') {
    return <NumberField field={field} meta={meta} />;
  }
  if (FIELD_OPTIONS[field]) {
    return <SelectField field={field} meta={meta} />;
  }
  if (meta.type === 'list' || meta.type === 'set') {
    return <ListField field={field} meta={meta} />;
  }
  if (longTextFields.includes(field) || meta.type === 'longtext') {
    return <LongTextField field={field} meta={meta} />;
  }

  // 默认：普通文本 / 密码框
  return <InputField field={field} meta={meta} />;
};

export default FieldRenderer;
