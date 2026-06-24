// webui-frontend/src/pages/Settings/fields/InputField.tsx
/**
 * 普通文本/密码类型配置字段组件。
 *
 * 渲染普通文本输入或密码输入（write_only 字段），
 * write_only 字段使用 Input.Password 组件，占位提示"输入新值（留空则不修改）"。
 */

import React from 'react';
import { Input } from 'antd';
import type { ConfigItem } from '../../../types';
import FieldWrapper from './FieldWrapper';

interface Props {
  field: string;
  meta: ConfigItem;
}

const InputField: React.FC<Props> = ({ field, meta }) => {
  if (meta.visibility === 'write_only') {
    return (
      <FieldWrapper field={field} meta={meta}>
        <Input.Password placeholder="输入新值（留空则不修改）" />
      </FieldWrapper>
    );
  }

  return (
    <FieldWrapper field={field} meta={meta}>
      <Input />
    </FieldWrapper>
  );
};

export default InputField;