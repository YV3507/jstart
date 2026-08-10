// webui-frontend/src/pages/Settings/fields/SelectField.tsx
/**
 * 下拉选择类型配置字段组件。
 *
 * 从 fieldConfig 的 FIELD_OPTIONS 中获取候选值列表，
 * 适用场景：日志格式、记忆后端类型等枚举型配置项。
 *
 * 注意：如果 fieldConfig 中未定义该字段的选项，组件返回 null 不渲染。
 */

import React from 'react';
import { Select } from 'antd';
import type { ConfigItem } from '@shared/types';
import { FIELD_OPTIONS } from '@shared/config/fieldConfig';
import FieldWrapper from './FieldWrapper';

interface Props {
  field: string;
  meta: ConfigItem;
}

const SelectField: React.FC<Props> = ({ field, meta }) => {
  const options = FIELD_OPTIONS[field];
  if (!options) return null;

  return (
    <FieldWrapper field={field} meta={meta}>
      <Select>
        {options.map((opt) => (
          <Select.Option key={opt.value} value={opt.value}>
            {opt.label}
          </Select.Option>
        ))}
      </Select>
    </FieldWrapper>
  );
};

export default SelectField;