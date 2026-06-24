// webui-frontend/src/pages/Settings/fields/NumberField.tsx
/**
 * 数字类型配置字段组件。
 *
 * 使用 Ant Design InputNumber 渲染整数或浮点数配置项，
 * 支持 min/max/step 等属性（由 fieldConfig 中定义的数字范围控制）。
 */

import React from 'react';
import { InputNumber } from 'antd';
import type { ConfigItem } from '../../../types';
import FieldWrapper from './FieldWrapper';

interface Props {
  field: string;
  meta: ConfigItem;
}

const NumberField: React.FC<Props> = ({ field, meta }) => {
  return (
    <FieldWrapper field={field} meta={meta}>
      <InputNumber style={{ width: '100%' }} />
    </FieldWrapper>
  );
};

export default NumberField;