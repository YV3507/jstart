// webui-frontend/src/components/common/RoleBonusSlider.tsx
/**
 * 记忆排序"助手加分"滑块组件。
 *
 * 控制记忆检索时对"assistant"角色消息的额外加权值（0-2 倍），
 * 值越大，机器人自己的历史消息在检索结果中的排序越靠前。
 *
 * 与 MemoryRankWeights（四维权重轨道）搭配使用，共同构成完整的记忆排序配置。
 */

import React from 'react';
import { Slider } from 'antd';

/** RoleBonusSlider 组件 Props */
interface Props {
  /** 当前加分值（0-2 小数），默认 1.0 */
  value?: number;
  /** 值变化回调 */
  onChange?: (value: number) => void;
  /** 是否禁用 */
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