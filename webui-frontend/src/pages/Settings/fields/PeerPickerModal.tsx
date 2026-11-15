// webui-frontend/src/pages/Settings/fields/PeerPickerModal.tsx
/**
 * 「从最近消息添加」选择器弹窗。
 *
 * 数据来自后端 `GET /api/peers/`：机器人最近实际收到过消息的用户/群
 * （在权限过滤之前记录），因此新群/新用户也能直接勾选加入白名单。
 *
 * 关键行为：
 *  - 按 picker 类型过滤：user → 用户；group → 群；wechat_raw_user → 微信原始 wxid；
 *  - 已经存在于目标列表、或已配置到其它等价列表的记录置灰不可选；
 *  - 微信字段写入时去掉 `wechat:u:` 前缀（后端字段存原始 wxid）；
 *  - 支持「从记忆库导入」作为历史会话兜底；
 *  - 提交时只返回新增值，由父组件合并去重。
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Modal, Input, Table, Tag, Button, Space, Typography, Empty } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { PeerItem } from '@shared/types/peers';
import { importPeersFromMemory, listPeers } from '@shared/services/peers';

const { Text } = Typography;

export interface PeerPickerModalProps {
  open: boolean;
  /** 目标配置字段名（用于标注「已配置」） */
  field: string;
  /** 选择器类型：user / group / wechat_raw_user */
  picker: string;
  /** 当前列表已有值（用于置灰与去重） */
  existing: string[];
  onCancel: () => void;
  onConfirm: (values: string[]) => void;
}

/** 按 picker 类型换算查询参数 */
function pickerQuery(picker: string): { kind?: 'user' | 'group'; platform?: string } {
  if (picker === 'group') return { kind: 'group' };
  if (picker === 'wechat_raw_user') return { platform: 'wechat', kind: 'user' };
  return { kind: 'user' };
}

/** 记录 → 写入配置字段的值 */
function peerValue(rec: PeerItem, picker: string): string {
  if (picker === 'wechat_raw_user') return rec.raw_id;
  return rec.id;
}

function formatTime(ts: number): string {
  if (!ts) return '-';
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(
    d.getDate(),
  ).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(
    d.getMinutes(),
  ).padStart(2, '0')}`;
}

const PeerPickerModal: React.FC<PeerPickerModalProps> = ({
  open,
  field,
  picker,
  existing,
  onCancel,
  onConfirm,
}) => {
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [items, setItems] = useState<PeerItem[]>([]);
  const [keyword, setKeyword] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [loadError, setLoadError] = useState('');

  const existingSet = useMemo(() => {
    return new Set(
      (Array.isArray(existing) ? existing : [])
        .map((v) => String(v ?? '').trim())
        .filter(Boolean),
    );
  }, [existing]);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const res = await listPeers({ ...pickerQuery(picker), limit: 500 });
      setItems(res.items || []);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : '加载来源失败');
    } finally {
      setLoading(false);
    }
  }, [picker]);

  useEffect(() => {
    if (!open) return;
    setSelected([]);
    setKeyword('');
    void load();
  }, [open, load]);

  /** 是否已经存在于目标列表（按完整 ID、原始 ID、微信前缀三种形态比较） */
  const isConfigured = useCallback(
    (rec: PeerItem): boolean => {
      if (rec.configured_in?.includes(field)) return true;
      const value = peerValue(rec, picker);
      if (existingSet.has(value)) return true;
      if (existingSet.has(rec.id)) return true;
      if (existingSet.has(rec.raw_id)) return true;
      return false;
    },
    [existingSet, field, picker],
  );

  const rows = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return items;
    return items.filter((rec) => {
      const haystack = [
        rec.id,
        rec.raw_id,
        rec.name || '',
        rec.alias || '',
        rec.group_id || '',
      ]
        .join(' ')
        .toLowerCase();
      return haystack.includes(kw);
    });
  }, [items, keyword]);

  const columns: ColumnsType<PeerItem> = [
    {
      title: '名称 / ID',
      dataIndex: 'id',
      render: (_: unknown, rec) => {
        const label = rec.alias || rec.name || '';
        const value = peerValue(rec, picker);
        return (
          <Space direction="vertical" size={0}>
            <Space size={4}>
              {label ? <Text strong>{label}</Text> : null}
              <Tag color={rec.platform === 'wechat' ? 'green' : 'blue'}>{rec.platform}</Tag>
              {rec.kind === 'group' ? <Tag>群</Tag> : <Tag>用户</Tag>}
            </Space>
            <Text type="secondary" style={{ fontSize: 12, wordBreak: 'break-all' }}>
              {value}
            </Text>
            {rec.group_id ? (
              <Text type="secondary" style={{ fontSize: 12 }}>
                来自群：{rec.group_id}
              </Text>
            ) : null}
          </Space>
        );
      },
    },
    { title: '最近出现', dataIndex: 'last_seen', width: 150, render: (v: number) => formatTime(v) },
    { title: '次数', dataIndex: 'count', width: 70 },
    {
      title: '状态',
      key: 'status',
      width: 110,
      render: (_: unknown, rec) =>
        isConfigured(rec) ? <Tag color="default">已配置</Tag> : <Tag color="success">可选</Tag>,
    },
  ];

  const handleImport = async () => {
    setImporting(true);
    try {
      await importPeersFromMemory();
      await load();
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : '导入失败');
    } finally {
      setImporting(false);
    }
  };

  const handleOk = () => {
    const values = rows
      .filter((rec) => selected.includes(rec.id))
      .map((rec) => peerValue(rec, picker))
      .filter(Boolean);
    onConfirm(Array.from(new Set(values)));
  };

  return (
    <Modal
      title="从最近消息添加"
      open={open}
      onCancel={onCancel}
      onOk={handleOk}
      okText={`添加${selected.length ? `（${selected.length}）` : ''}`}
      okButtonProps={{ disabled: selected.length === 0 }}
      cancelText="取消"
      width={760}
      destroyOnClose
    >
      <Space direction="vertical" style={{ width: '100%' }} size={8}>
        <Space style={{ width: '100%' }} wrap>
          <Input.Search
            allowClear
            placeholder="搜索 ID / 名称 / 群号"
            style={{ width: 320 }}
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
          />
          <Button loading={importing} onClick={handleImport}>
            从记忆库导入
          </Button>
        </Space>
        <Text type="secondary" style={{ fontSize: 12 }}>
          列表来自机器人最近实际收到的消息（仅本机记录，管理员可见）；群内成员身份只在对应群内有效。
        </Text>
        {loadError ? <Text type="danger">{loadError}</Text> : null}
        <Table
          size="small"
          rowKey="id"
          loading={loading}
          columns={columns}
          dataSource={rows}
          pagination={false}
          scroll={{ y: 360 }}
          rowSelection={{
            selectedRowKeys: selected,
            onChange: (keys) => setSelected(keys as string[]),
            getCheckboxProps: (rec) => ({ disabled: isConfigured(rec) }),
          }}
          locale={{ emptyText: <Empty description="还没有收到过消息时可先让用户/群发一条" /> }}
        />
      </Space>
    </Modal>
  );
};

export default PeerPickerModal;
