// webui-mobile/src/pages/Settings/PeerPicker.tsx
/**
 * 「从最近消息添加」来源选择器（移动端版）。
 *
 * 数据来自后端 GET /api/peers/：机器人最近实际收到过消息的用户/群
 * （权限过滤之前记录），因此新群/新用户也能直接勾选加入白名单。
 *
 * 行为与桌面端 PeerPickerModal 对齐：
 *  - 按 picker 类型过滤 user / group；
 *  - 已存在于目标列表（或其它等价列表）的来源置灰不可选；
 *  - 支持「从记忆库导入」作为历史会话兜底；
 *  - 确认时只返回新增值，由父组件合并去重。
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Button,
  Checkbox,
  Empty,
  List,
  Popup,
  SearchBar,
  SpinLoading,
  Tag,
  Toast,
} from 'antd-mobile';
import type { PeerItem } from '@shared/types/peers';
import { importPeersFromMemory, listPeers } from '@shared/services/peers';

interface Props {
  open: boolean;
  /** 目标配置字段名（用于标注「已配置」） */
  field: string;
  /** 选择器类型：user / group */
  picker: string;
  /** 当前列表已有值（用于置灰与去重） */
  existing: string[];
  onClose: () => void;
  onConfirm: (values: string[]) => void;
}

const PeerPicker: React.FC<Props> = ({ open, field, picker, existing, onClose, onConfirm }) => {
  const [items, setItems] = useState<PeerItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState('');

  const existingSet = useMemo(
    () =>
      new Set(
        (Array.isArray(existing) ? existing : [])
          .map((value) => String(value ?? '').trim())
          .filter(Boolean),
      ),
    [existing],
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await listPeers({
        kind: picker === 'group' ? 'group' : 'user',
        limit: 500,
      });
      setItems(res.items || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载来源失败');
    } finally {
      setLoading(false);
    }
  }, [picker]);

  useEffect(() => {
    if (!open) return;
    setSelected([]);
    setKeyword('');
    setError('');
    void load();
  }, [open, load]);

  /** 是否已存在于目标列表（完整 ID / 原始 ID / 其它等价列表） */
  const isConfigured = useCallback(
    (rec: PeerItem): boolean => {
      if (rec.configured_in?.includes(field)) return true;
      return existingSet.has(rec.id) || existingSet.has(rec.raw_id);
    },
    [existingSet, field],
  );

  const rows = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return items;
    return items.filter((rec) => {
      const haystack = [rec.id, rec.raw_id, rec.name || '', rec.alias || '', rec.group_id || '']
        .join(' ')
        .toLowerCase();
      return haystack.includes(kw);
    });
  }, [items, keyword]);

  const toggle = (rec: PeerItem) => {
    if (isConfigured(rec)) return;
    setSelected((prev) =>
      prev.includes(rec.id) ? prev.filter((id) => id !== rec.id) : [...prev, rec.id],
    );
  };

  const handleImport = async () => {
    setImporting(true);
    try {
      const res = await importPeersFromMemory();
      Toast.show({ icon: 'success', content: `已导入 ${res.added} 条来源` });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入失败');
    } finally {
      setImporting(false);
    }
  };

  const handleConfirm = () => {
    const values = rows
      .filter((rec) => selected.includes(rec.id))
      .map((rec) => rec.id)
      .filter(Boolean);
    onConfirm(Array.from(new Set(values)));
  };

  return (
    <Popup
      visible={open}
      onMaskClick={onClose}
      position="bottom"
      bodyStyle={{ height: '82vh', display: 'flex', flexDirection: 'column' }}
      destroyOnClose
    >
      <div
        style={{
          padding: '12px 16px',
          fontWeight: 600,
          borderBottom: '1px solid #f0f0f0',
          flexShrink: 0,
        }}
      >
        从最近消息添加
      </div>

      <div style={{ padding: '8px 12px', display: 'flex', gap: 8, flexShrink: 0 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <SearchBar
            placeholder="搜索 ID / 名称 / 群号"
            value={keyword}
            onChange={setKeyword}
          />
        </div>
        <Button size="small" loading={importing} onClick={handleImport} style={{ flexShrink: 0 }}>
          记忆库导入
        </Button>
      </div>

      <div style={{ padding: '0 16px 6px', fontSize: 11, color: '#999', flexShrink: 0 }}>
        列表来自机器人最近实际收到的消息，群内成员身份只在对应群内有效。
      </div>

      {error ? (
        <div style={{ padding: '0 16px 6px', color: '#ff4d4f', fontSize: 12 }}>{error}</div>
      ) : null}

      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto' }}>
        {loading ? (
          <div style={{ textAlign: 'center', padding: 40 }}>
            <SpinLoading />
          </div>
        ) : rows.length === 0 ? (
          <Empty description="暂无可选来源，可先让用户/群发一条消息" style={{ padding: 40 }} />
        ) : (
          <List>
            {rows.map((rec) => {
              const configured = isConfigured(rec);
              const checked = selected.includes(rec.id);
              return (
                <List.Item
                  key={rec.id}
                  prefix={<Checkbox checked={checked} disabled={configured} />}
                  description={
                    <span style={{ fontSize: 12, wordBreak: 'break-all' }}>
                      {rec.id}
                      {rec.group_id ? ` · 来自群 ${rec.group_id}` : ''}
                    </span>
                  }
                  extra={
                    configured ? (
                      <Tag color="default" fill="outline">
                        已配置
                      </Tag>
                    ) : (
                      <Tag color="primary" fill="outline">
                        {rec.platform}
                      </Tag>
                    )
                  }
                  onClick={() => toggle(rec)}
                >
                  <span style={{ opacity: configured ? 0.45 : 1 }}>
                    {rec.alias || rec.name || rec.raw_id || rec.id}
                  </span>
                </List.Item>
              );
            })}
          </List>
        )}
      </div>

      <div
        style={{
          padding: '8px 12px',
          borderTop: '1px solid #f0f0f0',
          display: 'flex',
          gap: 8,
          flexShrink: 0,
        }}
      >
        <Button block onClick={onClose}>
          取消
        </Button>
        <Button
          block
          color="primary"
          disabled={selected.length === 0}
          onClick={handleConfirm}
        >
          添加{selected.length > 0 ? `（${selected.length}）` : ''}
        </Button>
      </div>
    </Popup>
  );
};

export default PeerPicker;
