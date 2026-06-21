// src/pages/Settings/fields/InputField.tsx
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