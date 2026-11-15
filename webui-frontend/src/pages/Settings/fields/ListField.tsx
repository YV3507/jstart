// webui-frontend/src/pages/Settings/fields/ListField.tsx
/**
 * 列表类型配置字段组件。
 *
 * 使用 Select（多选模式）渲染列表型配置项，如白名单 ID、黑名单列表等。
 * 支持"批量编辑"模式：弹窗中每行一个值，按换行符分割。
 *
 * 配置项如 ADMIN_IDS、ALLOWED_GROUP_IDS 等使用此组件。
 */

import React, { useEffect, useState } from 'react';
import { Select, Button, Modal, Input, Typography, Form, Space } from 'antd';
import { EditOutlined, PlusOutlined } from '@ant-design/icons';
import type { ConfigItem } from '@shared/types';
import { listPeers } from '@shared/services/peers';
import FieldWrapper from './FieldWrapper';
import PeerPickerModal from './PeerPickerModal';

/** value → 展示名 的跨组件缓存（一次页面加载内复用，避免每个列表字段各请求一次） */
let peerLabelCache: Record<string, string> | null = null;

const { Text } = Typography;

/** ListField 组件 Props */
interface Props {
  /** 配置字段名称 */
  field: string;
  /** 字段元数据 */
  meta: ConfigItem;
  /** 是否显示批量编辑按钮（由上层判断，如管理员 ID 列表需要此功能） */
  showBulkEdit?: boolean;
}

const ListField: React.FC<Props> = ({ field, meta, showBulkEdit = false }) => {
  const [bulkVisible, setBulkVisible] = useState(false);
  const [bulkText, setBulkText] = useState('');
  const [peerVisible, setPeerVisible] = useState(false);
  const [peerLabels, setPeerLabels] = useState<Record<string, string>>({});
  const form = Form.useFormInstance();
  const canPickPeer = Boolean(meta.picker) && meta.visibility === 'read_write';

  // 已有 ID → 名称回填：列表里显示「别名/昵称」，而不是裸 ID
  useEffect(() => {
    if (!canPickPeer) return;
    if (peerLabelCache) {
      setPeerLabels(peerLabelCache);
      return;
    }
    let cancelled = false;
    listPeers({ limit: 500 })
      .then((res) => {
        if (cancelled) return;
        const map: Record<string, string> = {};
        (res.items || []).forEach((rec) => {
          const label = rec.alias || rec.name || '';
          if (!label) return;
          map[rec.id] = label;
          // 微信字段保存的是原始 wxid，需要再映射一份
          map[rec.raw_id] = label;
        });
        peerLabelCache = map;
        setPeerLabels(map);
      })
      .catch(() => {
        /* 名称回填失败不影响编辑 */
      });
    return () => {
      cancelled = true;
    };
  }, [canPickPeer]);

  const openBulkEditor = () => {
    const current = form.getFieldValue(field);
    const list = Array.isArray(current) ? current : [];
    setBulkText(list.join('\n'));
    setBulkVisible(true);
  };

  const applyBulkEdit = () => {
    const lines = bulkText
      .split('\n')
      .map((s) => s.trim())
      .filter((s) => s !== '');
    form.setFieldsValue({ [field]: lines });
    setBulkVisible(false);
  };

  /** 合并选择器返回值：只追加、去重，保持用户原有顺序 */
  const applyPeerSelection = (values: string[]) => {
    const current = form.getFieldValue(field);
    const list = Array.isArray(current) ? current.map((v: unknown) => String(v)) : [];
    const merged = Array.from(new Set([...list, ...values.filter(Boolean)]));
    form.setFieldsValue({ [field]: merged });
    setPeerVisible(false);
  };

  const bulkButton = showBulkEdit ? (
    <Button
      size="small"
      icon={<EditOutlined />}
      onClick={openBulkEditor}
      style={{ marginLeft: 8, flexShrink: 0 }}
    >
      批量编辑
    </Button>
  ) : undefined;

  const pickerButton = canPickPeer ? (
    <Button
      size="small"
      icon={<PlusOutlined />}
      onClick={() => setPeerVisible(true)}
      style={{ marginLeft: 8, flexShrink: 0 }}
    >
      从最近消息添加
    </Button>
  ) : undefined;

  const extraLabelContent = pickerButton || bulkButton ? (
    <Space size={0} wrap>
      {pickerButton}
      {bulkButton}
    </Space>
  ) : undefined;

  return (
    <>
      <FieldWrapper
        field={field}
        meta={meta}
        extraLabelContent={extraLabelContent}
        getValueFromEvent={(value: string[]) => value}
        getValueProps={(value: string[] | undefined) => ({
          value: value ?? [],
        })}
        style={{ maxHeight: 100, overflowY: 'auto' }}
      >
        <Select
          mode="tags"
          placeholder="输入后回车"
          style={{ width: '100%' }}
          tokenSeparators={[',']}
          maxTagCount="responsive"
          options={Object.entries(peerLabels).map(([value, label]) => ({ value, label }))}
          getPopupContainer={() => document.body}
        />
      </FieldWrapper>

      {canPickPeer && (
        <PeerPickerModal
          open={peerVisible}
          field={field}
          picker={String(meta.picker)}
          existing={(form.getFieldValue(field) as string[]) || []}
          onCancel={() => setPeerVisible(false)}
          onConfirm={applyPeerSelection}
        />
      )}

      {showBulkEdit && (
        <Modal
          title={`批量编辑 ${field}`}
          open={bulkVisible}
          onOk={applyBulkEdit}
          onCancel={() => setBulkVisible(false)}
          okText="应用"
          cancelText="取消"
          width={600}
        >
          <Text type="secondary" style={{ display: 'block', marginBottom: 8 }}>
            每行一个词，保存后将替换当前列表。
          </Text>
          <Input.TextArea
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            rows={12}
            style={{ fontFamily: 'monospace' }}
          />
        </Modal>
      )}
    </>
  );
};

export default ListField;