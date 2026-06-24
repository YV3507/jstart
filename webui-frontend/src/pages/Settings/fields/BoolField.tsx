// webui-frontend/src/pages/Settings/fields/BoolField.tsx
/**
 * 布尔类型配置字段组件。
 *
 * 使用 Ant Design Switch 开关组件渲染，通过 valuePropName="checked" 将
 * Form.Item 的值映射为 Switch 的 checked 属性。
 */

import React from 'react';
import { Switch } from 'antd';
import type { ConfigItem } from '../../../types';
import FieldWrapper from './FieldWrapper';

interface Props {
  field: string;
  meta: ConfigItem;
}

const BoolField: React.FC<Props> = ({ field, meta }) => {
  return (
    <FieldWrapper field={field} meta={meta} valuePropName="checked">
      <Switch />
    </FieldWrapper>
  );
};

export default BoolField;