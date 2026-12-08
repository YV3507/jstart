// webui-mobile/src/pages/Settings/fields.tsx
/**
 * 移动端配置字段组件集合。
 * 根据字段元数据渲染对应的 antd-mobile 控件，全部返回 Form.Item。
 */

import React, { useEffect, useState } from 'react';
import { Form, Input, Switch, Selector, Slider, TextArea, Tag, Button } from 'antd-mobile';
import type { ConfigItem } from '@shared/types';
import { FIELD_TOOLTIPS, FIELD_OPTIONS } from '@shared/config/fieldConfig';
import PeerPicker from './PeerPicker';

/** Slider 单值模式：将 SliderValue（number | [number, number]）收敛为 number */
const toSliderNumber = (v: number | [number, number]): number =>
  Array.isArray(v) ? v[0] : v;

/** 字段说明（tooltip 文本 + 需重启标记） */
function renderHint(field: string, meta: ConfigItem): React.ReactNode {
  const parts: string[] = [];
  const desc = FIELD_TOOLTIPS[field];
  if (desc) parts.push(desc);
  if (meta.needs_restart && meta.visibility === 'read_write') {
    parts.push('修改后需重启才能生效');
  }
  if (meta.visibility === 'read_only') parts.push('需重启生效（仅文件配置）');
  if ((meta.type === 'int' || meta.type === 'float') && meta.default != null) {
    parts.push(`默认值：${meta.default}`);
  }
  const text = parts.join('；');
  const needsRestart = meta.needs_restart || meta.visibility === 'read_only';
  return (
    <div>
      {text && <div style={{ color: '#999', fontSize: 12, lineHeight: 1.5 }}>{text}</div>}
      {needsRestart && (
        <Tag color="warning" fill="outline" style={{ marginTop: 4 }}>
          需重启
        </Tag>
      )}
    </div>
  );
}

interface FieldComponentProps {
  field: string;
  meta: ConfigItem;
}

/** 数字输入（string ↔ number 转换） */
const NumberInput: React.FC<{
  value?: number;
  onChange?: (v: number | undefined) => void;
  placeholder?: string;
  disabled?: boolean;
}> = ({ value, onChange, placeholder, disabled }) => (
  <Input
    type="number"
    value={value == null ? '' : String(value)}
    onChange={(v) => {
      if (v === '') {
        onChange?.(undefined);
        return;
      }
      const n = Number(v);
      if (!isNaN(n)) onChange?.(n);
    }}
    placeholder={placeholder}
    disabled={disabled}
  />
);

/** bool 类型 */
export const BoolField: React.FC<FieldComponentProps> = ({ field, meta }) => (
  <Form.Item
    name={field}
    label={meta.label || field}
    valuePropName="checked"
    help={renderHint(field, meta)}
  >
    <Switch disabled={meta.visibility !== 'read_write'} />
  </Form.Item>
);

/** int / float 类型 */
export const NumberField: React.FC<FieldComponentProps> = ({ field, meta }) => (
  <Form.Item
    name={field}
    label={meta.label || field}
    help={renderHint(field, meta)}
  >
    <NumberInput disabled={meta.visibility !== 'read_write'} placeholder="请输入数值" />
  </Form.Item>
);

/** 枚举下拉类型（FIELD_OPTIONS 定义候选值） */
export const SelectField: React.FC<FieldComponentProps> = ({ field, meta }) => {
  const options = FIELD_OPTIONS[field] || [];
  return (
    <Form.Item
      name={field}
      label={meta.label || field}
      help={renderHint(field, meta)}
    >
      <Selector
        options={options}
        disabled={meta.visibility !== 'read_write'}
      />
    </Form.Item>
  );
};

/** 列表/集合类型（文本换行编辑，自动转数组；picker 字段支持从最近消息添加） */
export const ListField: React.FC<FieldComponentProps> = ({ field, meta }) => {
  const canPickPeer = Boolean(meta.picker) && meta.visibility === 'read_write';
  return (
    <Form.Item name={field} label={meta.label || field} help={renderHint(field, meta)}>
      <ListEditor
        field={field}
        picker={String(meta.picker || '')}
        canPickPeer={canPickPeer}
        disabled={meta.visibility !== 'read_write'}
      />
    </Form.Item>
  );
};

const ListEditor: React.FC<{
  value?: string[];
  onChange?: (v: string[]) => void;
  field: string;
  picker: string;
  canPickPeer: boolean;
  disabled?: boolean;
}> = ({ value, onChange, field, picker, canPickPeer, disabled }) => {
  const [pickerOpen, setPickerOpen] = useState(false);
  const list = Array.isArray(value) ? value.map((item) => String(item)) : [];

  /** 合并选择器返回值：只追加、去重，保持原有顺序 */
  const applySelection = (values: string[]) => {
    const merged = Array.from(new Set([...list, ...values.filter(Boolean)]));
    onChange?.(merged);
    setPickerOpen(false);
  };

  return (
    <div>
      <TextArea
        value={list.join('\n')}
        onChange={(v) =>
          onChange?.(
            v
              .split(/[\n,，]/)
              .map((s) => s.trim())
              .filter(Boolean),
          )
        }
        rows={3}
        disabled={disabled}
        placeholder="多个值用逗号或换行分隔"
      />
      {canPickPeer ? (
        <div style={{ marginTop: 6 }}>
          <Button
            size="mini"
            fill="outline"
            disabled={disabled}
            onClick={() => setPickerOpen(true)}
          >
            从最近消息添加
          </Button>
        </div>
      ) : null}
      {canPickPeer ? (
        <PeerPicker
          open={pickerOpen}
          field={field}
          picker={picker}
          existing={list}
          onClose={() => setPickerOpen(false)}
          onConfirm={applySelection}
        />
      ) : null}
    </div>
  );
};

/** 长文本类型 */
export const LongTextField: React.FC<FieldComponentProps> = ({ field, meta }) => (
  <Form.Item
    name={field}
    label={meta.label || field}
    help={renderHint(field, meta)}
  >
    <TextArea
      rows={4}
      disabled={meta.visibility !== 'read_write'}
      placeholder="请输入内容"
      style={{ '--font-size': '14px' } as React.CSSProperties}
    />
  </Form.Item>
);

/** 普通文本 / 密码类型 */
export const InputField: React.FC<FieldComponentProps> = ({ field, meta }) => (
  <Form.Item
    name={field}
    label={meta.label || field}
    help={renderHint(field, meta)}
  >
    <Input
      type={field.toLowerCase().includes('key') || field.toLowerCase().includes('secret') || field.toLowerCase().includes('token') ? 'password' : 'text'}
      disabled={meta.visibility !== 'read_write'}
      clearable
      placeholder="请输入"
    />
  </Form.Item>
);

/** 多级 TopK（3 个数字输入） */
export const MultiTopKField: React.FC<FieldComponentProps> = ({ field, meta }) => (
  <Form.Item
    name={field}
    label={meta.label || field}
    help={renderHint(field, meta)}
    getValueProps={(val: any) => ({
      value: Array.isArray(val) && val.length >= 3 ? val.slice(0, 3) : [5, 8, 15],
    })}
  >
    <TopKInput disabled={meta.visibility !== 'read_write'} />
  </Form.Item>
);

const TopKInput: React.FC<{
  value?: number[];
  onChange?: (v: number[]) => void;
  disabled?: boolean;
}> = ({ value, onChange, disabled }) => {
  const safe = Array.isArray(value) ? value : [5, 8, 15];
  const labels = ['简单', '中等', '复杂'];
  const handleChange = (index: number, val: number | undefined) => {
    if (!onChange) return;
    const next = [...safe];
    next[index] = val ?? 0;
    onChange(next);
  };
  return (
    <div style={{ display: 'flex', gap: 8 }}>
      {labels.map((lb, i) => (
        <div key={lb} style={{ flex: 1 }}>
          <div style={{ fontSize: 11, color: '#999', textAlign: 'center', marginBottom: 4 }}>
            {lb}
          </div>
          <NumberInput
            value={safe[i]}
            onChange={(v) => handleChange(i, v)}
            disabled={disabled}
          />
        </div>
      ))}
    </div>
  );
};

/** 记忆排序权重（4 个滑杆，值 0-1） */
export const MemoryRankWeightsField: React.FC<FieldComponentProps> = ({ field, meta }) => (
  <Form.Item
    name={field}
    label={meta.label || field}
    help={renderHint(field, meta)}
  >
    <WeightsSlider disabled={meta.visibility !== 'read_write'} />
  </Form.Item>
);

const WEIGHT_ITEMS = [
  { key: 'sim', label: '相似度', color: '#667eea' },
  { key: 'time', label: '时效性', color: '#52c41a' },
  { key: 'importance', label: '重要性', color: '#faad14' },
  { key: 'access', label: '访问频次', color: '#ff4d4f' },
];

const WeightsSlider: React.FC<{
  value?: Record<string, number>;
  onChange?: (v: Record<string, number>) => void;
  disabled?: boolean;
}> = ({ value, onChange, disabled }) => {
  const v = value || { sim: 0.5, time: 0.3, importance: 0.1, access: 0.1 };
  return (
    <div>
      {WEIGHT_ITEMS.map((item) => (
        <div key={item.key} style={{ marginBottom: 12 }}>
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              fontSize: 12,
              marginBottom: 4,
            }}
          >
            <span style={{ color: '#666' }}>
              <span
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: 2,
                  background: item.color,
                  display: 'inline-block',
                  marginRight: 4,
                }}
              />
              {item.label}
            </span>
            <span style={{ color: '#333', fontWeight: 500 }}>
              {Math.round((v[item.key] ?? 0) * 100)}%
            </span>
          </div>
          <Slider
            min={0}
            max={1}
            step={0.05}
            value={v[item.key] ?? 0}
            onChange={(val) => {
              onChange?.({ ...v, [item.key]: toSliderNumber(val) });
            }}
            disabled={disabled}
          />
        </div>
      ))}
    </div>
  );
};

/** 助手回复额外加分（单个滑杆 0-1） */
export const RoleBonusSliderField: React.FC<FieldComponentProps> = ({ field, meta }) => (
  <Form.Item
    name={field}
    label={meta.label || field}
    help={renderHint(field, meta)}
  >
    <BonusSlider disabled={meta.visibility !== 'read_write'} />
  </Form.Item>
);

const BonusSlider: React.FC<{
  value?: number;
  onChange?: (v: number) => void;
  disabled?: boolean;
}> = ({ value, onChange, disabled }) => {
  const [val, setVal] = useState<number>(value ?? 0);
  useEffect(() => {
    if (value != null) setVal(value);
  }, [value]);
  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
        <span style={{ color: '#666' }}>加成幅度</span>
        <span style={{ color: '#333', fontWeight: 500 }}>{Math.round(val * 100)}%</span>
      </div>
      <Slider
        min={0}
        max={1}
        step={0.05}
        value={val}
        onChange={(v) => {
          const num = toSliderNumber(v);
          setVal(num);
          onChange?.(num);
        }}
        disabled={disabled}
      />
    </div>
  );
};
