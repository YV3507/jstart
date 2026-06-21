// src/pages/Settings/fields/SelectField.tsx
import React from 'react';
import { Select } from 'antd';
import type { ConfigItem } from '../../../types';
import { FIELD_OPTIONS } from '../fieldConfig';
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