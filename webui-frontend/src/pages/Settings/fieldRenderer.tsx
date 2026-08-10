// webui-frontend/src/pages/Settings/fieldRenderer.tsx
/**
 * 配置字段动态渲染器。
 *
 * 根据字段类型（bool / number / select / list / longtext / multitopk / text）
 * 委派到对应的专用子组件渲染。
 *
 * 特殊处理：
 *  - memory_rank_weights → MemoryRankWeights 复合组件
 *  - memory_role_bonus → RoleBonusSlider 复合组件
 *  - 其他字段按 type 映射到对应的 Field 组件
 *  - 未知类型的字段返回 null（不渲染）
 */

import React from 'react';
import { Tooltip, Tag, Form } from 'antd';
import type { ConfigItem } from '@shared/types';
import { FIELD_TOOLTIPS, FIELD_OPTIONS } from '@shared/config/fieldConfig';

// 导入各独立字段组件
import BoolField from './fields/BoolField';
import NumberField from './fields/NumberField';
import SelectField from './fields/SelectField';
import ListField from './fields/ListField';
import LongTextField from './fields/LongTextField';
import MultiTopKField from './fields/MultiTopKField';
import InputField from './fields/InputField';

// 记忆排序相关组件
import MemoryRankWeights from '../../components/common/MemoryRankWeights';
import RoleBonusSlider from '../../components/common/RoleBonusSlider';

interface FieldRendererProps {
  field: string;
  meta: ConfigItem;
}

// 提取公共的 label 生成逻辑（与 FieldWrapper 风格一致但独立使用）
function getLabel(field: string, meta: ConfigItem): React.ReactNode {
  const labelText = meta.label || field;

  const parts: string[] = [];
  const desc = FIELD_TOOLTIPS[field];
  if (desc) parts.push(desc);
  if (meta.needs_restart && meta.visibility === 'read_write') {
    parts.push('⚠️ 修改后需重启才能生效');
  }
  if (meta.visibility === 'read_only') parts.push('⚠️ 需重启生效（仅文件配置）');
  if ((meta.type === 'int' || meta.type === 'float') && meta.default != null) {
    parts.push(`默认值：${meta.default}`);
  }
  const tooltipText = parts.join('；');

  return (
    <Tooltip title={tooltipText}>
      <span style={{ wordBreak: 'break-word' }}>
        {labelText}
        {meta.needs_restart || meta.visibility === 'read_only' ? (
          <Tag color="orange" style={{ marginLeft: 8, fontSize: 11 }}>
            需重启
          </Tag>
        ) : null}
      </span>
    </Tooltip>
  );
}

const FieldRenderer: React.FC<FieldRendererProps> = ({ field, meta }) => {
  // 需要批量编辑的字段
  const bulkEditableFields = [
    'keyword_list',
    'content_blacklist',
    'admin_ids',
    'allowed_group_ids',
    'allowed_friend_ids',
    'blacklist_user_ids',
  ];
  const isBulkEditable = meta.visibility === 'read_write' && bulkEditableFields.includes(field);

  // 长文本字段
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
  const isLongText = longTextFields.includes(field);

  // ---------- 特殊字段直接渲染 ----------
  if (field === 'memory_rank_weights') {
    return (
      <Form.Item
        name={field}
        label={getLabel(field, meta)}
        getValueFromEvent={(val: any) => val}
      >
        <MemoryRankWeights disabled={meta.visibility !== 'read_write'} />
      </Form.Item>
    );
  }

  if (field === 'memory_role_bonus') {
    return (
      <Form.Item name={field} label={getLabel(field, meta)}>
        <RoleBonusSlider disabled={meta.visibility !== 'read_write'} />
      </Form.Item>
    );
  }

  if (field === 'rag_multi_recall_topk_list') {
    return <MultiTopKField field={field} meta={meta} />;
  }

  // ---------- 根据类型分发 ----------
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
    return <ListField field={field} meta={meta} showBulkEdit={isBulkEditable} />;
  }

  if (isLongText) {
    return <LongTextField field={field} meta={meta} />;
  }

  // 默认：普通文本 / 密码框
  return <InputField field={field} meta={meta} />;
};

export default FieldRenderer;