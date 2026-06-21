// src/pages/Settings/fields/NumberField.tsx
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