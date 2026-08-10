// webui-frontend/src/pages/Settings/fields/FieldWrapper.tsx
/**
 * 配置字段通用包装器组件。
 *
 * 为所有类型的配置字段提供统一的外层结构：
 *  - 标签渲染（含 Tooltip 说明、重启标记）
 *  - Form.Item 封装
 *  - 只读状态禁用
 *  - 额外 label 内容插槽（如批量编辑按钮）
 *
 * 所有字段组件（InputField、BoolField、NumberField 等）都通过此组件包裹，
 * 保证配置页面的视觉和交互一致性。
 */
import React from 'react';
import { Form, Tag, Tooltip } from 'antd';
import type { ConfigItem } from '@shared/types';
import { FIELD_TOOLTIPS } from '@shared/config/fieldConfig';

/** FieldWrapper 组件 Props */
interface FieldWrapperProps {
  /** 配置字段名称（对应后端配置键名） */
  field: string;
  /** 字段元数据（标签、可见性、类型、默认值等） */
  meta: ConfigItem;
  /** 子节点（具体的表单控件，如 Switch、Input、InputNumber 等） */
  children: React.ReactNode;
  /** 插入到 label 右侧的额外内容，如批量编辑按钮 */
  extraLabelContent?: React.ReactNode;
  /** 直接传递给 Form.Item 的 valuePropName，如 Switch 用 "checked" */
  valuePropName?: string;
  /** 自定义 Form.Item getValueFromEvent */
  getValueFromEvent?: (...args: any[]) => any;
  /** 自定义 Form.Item getValueProps */
  getValueProps?: (value: any) => any;
  /** 自定义样式 */
  style?: React.CSSProperties;
}

const FieldWrapper: React.FC<FieldWrapperProps> = ({
  field,
  meta,
  children,
  extraLabelContent,
  valuePropName,
  getValueFromEvent,
  getValueProps,
  style,
}) => {
  const labelText = meta.label || field;
  const isReadOnly = meta.visibility === 'read_only';
  const isEditable = meta.visibility === 'read_write';

  const buildTooltip = (): string => {
    const parts: string[] = [];
    const desc = FIELD_TOOLTIPS[field];
    if (desc) parts.push(desc);
    if (isReadOnly) parts.push('⚠️ 需重启生效');
    if ((meta.type === 'int' || meta.type === 'float') && meta.default != null) {
      parts.push(`默认值：${meta.default}`);
    }
    return parts.join('；');
  };

  const label = (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', width: '100%' }}>
      <Tooltip title={buildTooltip()}>
        <span style={{ wordBreak: 'break-word' }}>
          {labelText}
          {isReadOnly && (
            <Tag color="orange" style={{ marginLeft: 8, fontSize: 11 }}>
              需重启
            </Tag>
          )}
        </span>
      </Tooltip>
      {extraLabelContent}
    </div>
  );

  if (!isEditable) {
    const displayValue = meta.value == null ? '' : String(meta.value);
    return (
      <Form.Item label={label}>
        <AntdInput disabled value={displayValue} />
      </Form.Item>
    );
  }

  return (
    <Form.Item
      name={field}
      label={label}
      valuePropName={valuePropName}
      getValueFromEvent={getValueFromEvent}
      getValueProps={getValueProps}
      style={style}
    >
      {children}
    </Form.Item>
  );
};

import { Input as AntdInput } from 'antd';

export default FieldWrapper;