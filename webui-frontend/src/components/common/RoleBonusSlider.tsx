// src/components/common/RoleBonusSlider.tsx
import React from 'react';
import { Slider } from 'antd';

interface Props {
  value?: number;       // 0-2 小数
  onChange?: (value: number) => void;
  disabled?: boolean;
}

const RoleBonusSlider: React.FC<Props> = ({ value, onChange, disabled }) => {
  return (
    <Slider
      min={0}
      max={2}
      step={0.01}
      value={value}
      onChange={onChange}
      disabled={disabled}
      tooltip={{
        formatter: (v) => {
          const val = v ?? 0;
          return `${Math.round(val * 100)}%（${val.toFixed(2)} 分）`;
        },
      }}
    />
  );
};

export default RoleBonusSlider;