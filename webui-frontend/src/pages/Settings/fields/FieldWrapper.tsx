// src/pages/Settings/fields/FieldWrapper.tsx
import React from 'react';
import { Form, Tag, Tooltip } from 'antd';
import type { ConfigItem } from '../../../types';
import { FIELD_TOOLTIPS } from '../fieldConfig';

interface FieldWrapperProps {
  field: string;
  meta: ConfigItem;
  children: React.ReactNode;
  /** 插入到 label 右侧的额外内容，如批量编辑按钮 */
  extraLabelContent?: React.ReactNode;
  /** 直接传递给 Form.Item 的其他属性 */
  valuePropName?: string;
  getValueFromEvent?: (...args: any[]) => any;
  getValueProps?: (value: any) => any;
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