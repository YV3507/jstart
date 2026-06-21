// src/pages/Settings/fields/BoolField.tsx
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