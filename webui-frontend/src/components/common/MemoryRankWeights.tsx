// webui-frontend/src/components/common/MemoryRankWeights.tsx
/**
 * 记忆排序权重轨道组件。
 *
 * 通过四段式拖拽轨道调节记忆检索的排序权重：
 *  - sim（相似度）：与查询的语义相似程度
 *  - time（时效性）：记忆的时间新鲜度
 *  - importance（重要性）：记忆被标记的重要程度
 *  - access（访问频次）：记忆被检索的次数热度
 *
 * 注意：此组件不包含"助手加分"（RoleBonusSlider 组件专责），
 * 四个权重之和始终为 100%，拖拽一把柄时其他把柄自动等比例收缩。
 */
import React, { useRef, useState, useEffect, useCallback } from 'react';
import { Tooltip } from 'antd';


/** 四维权重值（0-1 小数） */
interface Weights {
  /** 语义相似度权重 */
  sim: number;
  /** 时效性权重 */
  time: number;
  /** 重要性权重 */
  importance: number;
  /** 访问频次权重 */
  access: number;
}

/** MemoryRankWeights 组件 Props */
interface Props {
  /** 当前权重值，未传入时使用默认值 { sim: 0.5, time: 0.3, importance: 0.1, access: 0.1 } */
  value?: Weights;
  /** 权重变化回调 */
  onChange?: (value: Weights) => void;
  /** 是否禁用拖拽调整 */
  disabled?: boolean;
}

const DEFAULT_WEIGHTS: Weights = { sim: 0.5, time: 0.3, importance: 0.1, access: 0.1 };

const MemoryRankWeights: React.FC<Props> = ({ value, onChange, disabled }) => {
  // 内部状态以百分比存储，方便拖拽计算
  const [weights, setWeights] = useState<Record<string, number>>(() => {
    const v = value || DEFAULT_WEIGHTS;
    return {
      sim: Math.round(v.sim * 100),
      time: Math.round(v.time * 100),
      importance: Math.round(v.importance * 100),
      access: Math.round(v.access * 100),
    };
  });

  const weightsRef = useRef(weights);
  weightsRef.current = weights;

  useEffect(() => {
    if (value) {
      const next = {
        sim: Math.round(value.sim * 100),
        time: Math.round(value.time * 100),
        importance: Math.round(value.importance * 100),
        access: Math.round(value.access * 100),
      };
      setWeights(next);
      weightsRef.current = next;
    }
  }, [value]);

  const trackRef = useRef<HTMLDivElement>(null);

  const keys = ['sim', 'time', 'importance', 'access'] as const;
  const colors = ['#667eea', '#52c41a', '#faad14', '#ff4d4f'];
  const labels: Record<string, string> = {
    sim: '相似度',
    time: '时效性',
    importance: '重要性',
    access: '访问频次',
  };

  const getPositions = useCallback(() => {
    const w = weightsRef.current;
    return [0, w.sim, w.sim + w.time, w.sim + w.time + w.importance, 100];
  }, []);

  const commitChange = useCallback(
    (newWeights: Record<string, number>) => {
      onChange?.({
        sim: newWeights.sim / 100,
        time: newWeights.time / 100,
        importance: newWeights.importance / 100,
        access: newWeights.access / 100,
      });
    },
    [onChange]
  );

  const handleMouseDown = (index: number) => (e: React.MouseEvent) => {
    if (disabled) return;
    e.preventDefault();
    const track = trackRef.current;
    if (!track) return;
    const rect = track.getBoundingClientRect();
    const totalWidth = rect.width;
    const startX = e.clientX;

    const startPositions = getPositions();
    const leftBound = startPositions[index - 1];
    const rightBound = startPositions[index + 1];

    const onMove = (moveEvent: MouseEvent) => {
      const dx = moveEvent.clientX - startX;
      const relativeX = startX + dx - rect.left;
      let newPercent = (relativeX / totalWidth) * 100;
      newPercent = Math.max(leftBound + 1, Math.min(rightBound - 1, newPercent));

      const newPositions = [...startPositions];
      newPositions[index] = Math.round(newPercent);

      const newWeights = {
        sim: newPositions[1] - newPositions[0],
        time: newPositions[2] - newPositions[1],
        importance: newPositions[3] - newPositions[2],
        access: newPositions[4] - newPositions[3],
      };

      const sum = newWeights.sim + newWeights.time + newWeights.importance + newWeights.access;
      if (sum !== 100) newWeights.access += 100 - sum;

      setWeights(newWeights);
      weightsRef.current = newWeights;
      commitChange(newWeights);
    };

    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };

    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const positions = getPositions();

  return (
    <div style={{ opacity: disabled ? 0.5 : 1, pointerEvents: disabled ? 'none' : 'auto' }}>
      <div
        ref={trackRef}
        style={{
          position: 'relative',
          width: '100%',
          height: 4,
          backgroundColor: '#f0f0f0',
          borderRadius: 7,
          overflow: 'visible',
          userSelect: 'none',
          marginBottom: 8,
        }}
      >
        {keys.map((key, i) => {
          const left = positions[i];
          const width = positions[i + 1] - positions[i];
          return (
            <div
              key={key}
              style={{
                position: 'absolute',
                left: `${left}%`,
                width: `${width}%`,
                height: '100%',
                backgroundColor: colors[i],
                opacity: 0.9,
                borderRadius: i === 0 ? '7px 0 0 7px' : i === 3 ? '0 7px 7px 0' : '0',
              }}
            />
          );
        })}

        {[1, 2, 3].map((index) => (
          <Tooltip
            key={`thumb-${index}`}
            title={`${labels[keys[index - 1]]} ${weights[keys[index - 1]]}% | ${labels[keys[index]]} ${weights[keys[index]]}%`}
            placement="top"
          >
            <div
              style={{
                position: 'absolute',
                left: `${positions[index]}%`,
                top: '50%',
                width: 6,
                height: 15,
                backgroundColor: '#fff',
                border: '2px solid #666',
                borderRadius: 3,
                transform: 'translate(-50%, -50%)',
                cursor: disabled ? 'default' : 'ew-resize',
                zIndex: 2,
                boxShadow: '0 0 2px rgba(0,0,0,0.3)',
              }}
              onMouseDown={handleMouseDown(index)}
            />
          </Tooltip>
        ))}
      </div>

      <div style={{ display: 'flex', justifyContent: 'space-around', fontSize: 12, color: '#666' }}>
        {keys.map((key, i) => (
          <span key={key} style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            <span
              style={{
                width: 10,
                height: 10,
                backgroundColor: colors[i],
                borderRadius: 2,
                display: 'inline-block',
              }}
            />
            {labels[key]}
          </span>
        ))}
      </div>
    </div>
  );
};

export default MemoryRankWeights;