// webui-frontend/src/pages/Settings/fields/MultiTopKField.tsx
/**
 * 多级 TopK 配置字段组件。
 *
 * 用于配置三个级别的 top_k 值（如记忆检索的简单/中等/复杂对应不同 top_k），
 * 三个 InputNumber 并列展示，分别对应 [low, medium, high]。
 *
 * 内部 MultiTopKInput 子组件处理数组值的读写和 onChange 转换。
 */

import React from 'react';
import { InputNumber } from 'antd';
import type { ConfigItem } from '../../../types';
import FieldWrapper from './FieldWrapper';

/** MultiTopKField 组件 Props */
interface Props {
  field: string;
  meta: ConfigItem;
}

const MultiTopKField: React.FC<Props> = ({ field, meta }) => {
  return (
    <FieldWrapper
      field={field}
      meta={meta}
      getValueFromEvent={(val: number[]) => val}
      getValueProps={(val: any) => ({
        value: Array.isArray(val) && val.length >= 3 ? val.slice(0, 3) : [5, 8, 15],
      })}
    >
      <MultiTopKInput />
    </FieldWrapper>
  );
};

const DEFAULT_VALUE: number[] = [5, 8, 15];

/**
 * 三 InputNumber 并列的内联组件。
 * 分别对应检索 top_k 的三个级别（简单/中等/复杂），值通过 onChange 以数组形式传递。
 */
const MultiTopKInput: React.FC<{
  value?: number[];
  onChange?: (value: number[]) => void;
}> = ({ value = DEFAULT_VALUE, onChange }) => {
  const safe = Array.isArray(value) ? value : DEFAULT_VALUE;
  const v0 = safe[0] ?? 5;
  const v1 = safe[1] ?? 8;
  const v2 = safe[2] ?? 15;

  const handleChange = (index: number, val: number | null) => {
    if (!onChange) return;
    const newVal = [...safe];
    newVal[index] = val ?? 0;
    onChange(newVal);
  };

  return (
    <div style={{ display: 'flex', gap: 8 }}>
      <InputNumber
        style={{ width: '100%' }}
        value={v0}
        onChange={(v) => handleChange(0, v)}
        min={1}
        max={50}
      />
      <InputNumber
        style={{ width: '100%' }}
        value={v1}
        onChange={(v) => handleChange(1, v)}
        min={1}
        max={50}
      />
      <InputNumber
        style={{ width: '100%' }}
        value={v2}
        onChange={(v) => handleChange(2, v)}
        min={1}
        max={50}
      />
    </div>
  );
};

export default MultiTopKField;
