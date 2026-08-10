// webui-mobile/src/pages/MemoryManage/index.tsx
/**
 * 长期记忆管理（移动端版）
 * - 双 Tab：列表视图 / 时间线视图
 * - 会话筛选（Popup 弹层）+ 关键词搜索 + 角色筛选
 * - 列表下拉加载更多，行内编辑/删除
 */

import React, { useState, useEffect, useCallback } from 'react';
import {
  Tabs,
  List,
  Tag,
  SearchBar,
  Button,
  Dialog,
  Form,
  TextArea,
  InfiniteScroll,
  Popup,
  Toast,
  SpinLoading,
} from 'antd-mobile';
import {
  getConversations,
  getMemoryList,
  getMemoryTimeline,
  deleteMemory,
  updateMemory,
} from '@shared/services/memory';
import type { ConversationInfo, MemoryItem } from '@shared/types';

const ROLE_LABEL: Record<string, string> = {
  user: '用户',
  assistant: '助手',
  summary: '摘要',
};

const ROLE_COLOR: Record<string, 'primary' | 'success' | 'warning'> = {
  user: 'primary',
  assistant: 'success',
  summary: 'warning',
};

const ROLE_FILTERS = [
  { label: '全部', value: undefined },
  { label: '用户', value: 'user' },
  { label: '助手', value: 'assistant' },
  { label: '摘要', value: 'summary' },
];

function formatTime(ts: number): string {
  if (!ts) return '-';
  const date = new Date(ts * 1000);
  const month = (date.getMonth() + 1).toString().padStart(2, '0');
  const day = date.getDate().toString().padStart(2, '0');
  const hour = date.getHours().toString().padStart(2, '0');
  const minute = date.getMinutes().toString().padStart(2, '0');
  return `${month}-${day} ${hour}:${minute}`;
}

// =============================================================================
// 列表视图
// =============================================================================
const ListView: React.FC<{
  conversationId?: string;
  onEdit: (item: MemoryItem) => void;
  onDelete: (item: MemoryItem) => void;
}> = ({ conversationId, onEdit, onDelete }) => {
  const [data, setData] = useState<MemoryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [keyword, setKeyword] = useState<string | undefined>(undefined);
  const [roleFilter, setRoleFilter] = useState<string | undefined>(undefined);
  const pageRef = React.useRef(1);
  // 请求序号：筛选/关键词/会话切换时丢弃旧响应，避免 stale response 覆盖新数据
  const fetchSeqRef = React.useRef(0);

  const fetchPage = useCallback(
    async (p: number, append: boolean): Promise<boolean> => {
      const seq = ++fetchSeqRef.current;
      setLoading(true);
      try {
        const res = await getMemoryList({
          conversation_id: conversationId,
          page: p,
          page_size: 20,
          keyword,
          role: roleFilter,
        });
        if (seq !== fetchSeqRef.current) return false;
        if (append) {
          setData((prev) => [...prev, ...res.items]);
        } else {
          setData(res.items);
        }
        setTotal(res.total);
        setHasMore(p * 20 < res.total);
        return true;
      } catch {
        if (seq !== fetchSeqRef.current) return false;
        Toast.show({ icon: 'fail', content: '加载记忆失败' });
        return false;
      } finally {
        // 仅最新请求负责 loading 状态
        if (seq === fetchSeqRef.current) setLoading(false);
      }
    },
    [conversationId, keyword, roleFilter],
  );

  useEffect(() => {
    pageRef.current = 1;
    fetchPage(1, false);
  }, [fetchPage]);

  const loadMore = async () => {
    if (loading) return;
    const next = pageRef.current + 1;
    const ok = await fetchPage(next, true);
    // 仅成功后推进页码：失败时保留当前页，避免缺页空洞
    if (ok) pageRef.current = next;
  };

  return (
    <div>
      {/* 搜索与角色筛选 */}
      <div style={{ padding: '0 12px 8px' }}>
        <SearchBar
          placeholder="搜索记忆内容"
          onSearch={(v) => setKeyword(v || undefined)}
          onClear={() => setKeyword(undefined)}
        />
        <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
          {ROLE_FILTERS.map((f) => (
            <Tag
              key={f.label}
              round
              color={roleFilter === f.value ? 'primary' : 'default'}
              fill={roleFilter === f.value ? 'solid' : 'outline'}
              onClick={() => setRoleFilter(f.value)}
              style={{ padding: '4px 12px', cursor: 'pointer' }}
            >
              {f.label}
            </Tag>
          ))}
        </div>
      </div>

      {/* 记忆列表 */}
      <div style={{ padding: '0 12px' }}>
        <div style={{ fontSize: 12, color: '#999', marginBottom: 8 }}>
          共 {total} 条记忆
        </div>
        {data.length === 0 && !loading ? (
          <div style={{ textAlign: 'center', color: '#999', padding: '50px 0' }}>
            暂无记忆数据
          </div>
        ) : (
          <List style={{ '--border-top': 'none' } as React.CSSProperties}>
            {data.map((item) => (
              <List.Item
                key={item.id}
                prefix={
                  <Tag color={ROLE_COLOR[item.metadata.role] || 'default'} fill="outline" round>
                    {ROLE_LABEL[item.metadata.role] || item.metadata.role}
                  </Tag>
                }
                description={
                  <div>
                    <div
                      style={{
                        fontSize: 12,
                        color: '#666',
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {item.metadata.content_preview || item.content || '（空）'}
                    </div>
                    <div style={{ fontSize: 11, color: '#bbb', marginTop: 4 }}>
                      {formatTime(item.metadata.timestamp)}
                      {item.metadata.importance != null &&
                        ` · 重要性 ${item.metadata.importance}`}
                    </div>
                  </div>
                }
                onClick={() => onEdit(item)}
                extra={
                  <span
                    onClick={(e) => {
                      e.stopPropagation();
                      onDelete(item);
                    }}
                    style={{ color: '#ff3141', fontSize: 13 }}
                  >
                    删除
                  </span>
                }
              >
                {item.metadata.content_preview
                  ? item.metadata.content_preview.slice(0, 12) + '…'
                  : item.content.slice(0, 12) + '…'}
              </List.Item>
            ))}
          </List>
        )}
        <InfiniteScroll loadMore={loadMore} hasMore={hasMore}>
          {loading ? (
            <div style={{ textAlign: 'center', padding: 12 }}>
              <SpinLoading />
            </div>
          ) : null}
        </InfiniteScroll>
      </div>
    </div>
  );
};

// =============================================================================
// 时间线视图
// =============================================================================
const TimelineView: React.FC<{ conversationId?: string }> = ({ conversationId }) => {
  const [items, setItems] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchTimeline = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getMemoryTimeline({ conversation_id: conversationId, limit: 100 });
      setItems(res.items);
    } catch {
      Toast.show({ icon: 'fail', content: '获取时间线失败' });
    } finally {
      setLoading(false);
    }
  }, [conversationId]);

  useEffect(() => {
    fetchTimeline();
  }, [fetchTimeline]);

  return (
    <div style={{ padding: 12 }}>
      {loading ? (
        <div style={{ textAlign: 'center', padding: 40 }}>
          <SpinLoading />
        </div>
      ) : items.length === 0 ? (
        <div style={{ textAlign: 'center', color: '#999', padding: 40 }}>
          {conversationId ? '该会话暂无记忆' : '暂无记忆数据'}
        </div>
      ) : (
        <div>
          {items.map((item) => (
            <div key={item.id} style={{ position: 'relative', paddingLeft: 16, marginBottom: 14 }}>
              {/* 时间轴圆点与连线 */}
              <div
                style={{
                  position: 'absolute',
                  left: 2,
                  top: 6,
                  width: 8,
                  height: 8,
                  borderRadius: '50%',
                  background: ROLE_COLOR[item.role] === 'success' ? '#52c41a' : ROLE_COLOR[item.role] === 'warning' ? '#faad14' : '#1677ff',
                }}
              />
              <div
                style={{
                  position: 'absolute',
                  left: 5.5,
                  top: 18,
                  bottom: -14,
                  width: 1,
                  background: '#eee',
                }}
              />
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
                <Tag color={ROLE_COLOR[item.role] || 'default'} fill="outline" round>
                  {ROLE_LABEL[item.role] || item.role}
                </Tag>
                {item.source_type && (
                  <Tag round style={{ fontSize: 11 }}>
                    {item.source_type}
                  </Tag>
                )}
                <span style={{ fontSize: 11, color: '#999' }}>{item.date}</span>
              </div>
              <div
                style={{
                  background: '#f6f8fa',
                  borderRadius: 8,
                  padding: '8px 12px',
                  fontSize: 13,
                  lineHeight: 1.6,
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-all',
                }}
              >
                {item.content}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

// =============================================================================
// MemoryManage — 主页面
// =============================================================================
const MemoryManage: React.FC = () => {
  const [conversations, setConversations] = useState<ConversationInfo[]>([]);
  const [selectedConversation, setSelectedConversation] = useState<string | undefined>(undefined);
  const [convPopupVisible, setConvPopupVisible] = useState(false);

  const [editVisible, setEditVisible] = useState(false);
  const [editingMemory, setEditingMemory] = useState<MemoryItem | null>(null);
  const [editForm] = Form.useForm();
  const [listRefreshKey, setListRefreshKey] = useState(0);

  const fetchConversations = useCallback(async () => {
    try {
      const res = await getConversations();
      setConversations(res);
    } catch {
      Toast.show({ icon: 'fail', content: '获取会话列表失败' });
    }
  }, []);

  useEffect(() => {
    fetchConversations();
  }, [fetchConversations]);

  const handleDelete = (item: MemoryItem) => {
    Dialog.confirm({
      content: '确认删除该记忆？',
      confirmText: '删除',
      onConfirm: async () => {
        try {
          await deleteMemory(item.id);
          Toast.show({ icon: 'success', content: '已删除' });
          // 强制刷新：通过切换 key 重新挂载列表视图
          setListRefreshKey((k) => k + 1);
        } catch {
          Toast.show({ icon: 'fail', content: '删除失败' });
        }
      },
    });
  };

  const openEdit = (item: MemoryItem) => {
    setEditingMemory(item);
    editForm.setFieldsValue({ content: item.content });
    setEditVisible(true);
  };

  const handleEditSave = async (values: { content: string }) => {
    if (!editingMemory) return;
    try {
      await updateMemory(editingMemory.id, values.content);
      Toast.show({ icon: 'success', content: '记忆已更新' });
      setEditVisible(false);
      setListRefreshKey((k) => k + 1);
    } catch {
      Toast.show({ icon: 'fail', content: '更新失败' });
    }
  };

  return (
    <div>
      {/* 会话筛选入口 */}
      <div style={{ padding: '0 12px 8px' }}>
        <Button
          size="small"
          color="primary"
          fill="outline"
          onClick={() => setConvPopupVisible(true)}
        >
          {selectedConversation ? `会话：${selectedConversation.slice(0, 14)}…` : '全部会话'}
        </Button>
      </div>

      <Tabs defaultActiveKey="list">
        <Tabs.Tab title="列表视图" key="list">
          <ListView
            key={`${selectedConversation || 'all'}-${listRefreshKey}`}
            conversationId={selectedConversation}
            onEdit={openEdit}
            onDelete={handleDelete}
          />
        </Tabs.Tab>
        <Tabs.Tab title="时间线视图" key="timeline">
          <TimelineView conversationId={selectedConversation} />
        </Tabs.Tab>
      </Tabs>

      {/* 会话选择弹层 */}
      <Popup
        visible={convPopupVisible}
        onMaskClick={() => setConvPopupVisible(false)}
        bodyStyle={{ borderTopLeftRadius: 16, borderTopRightRadius: 16, maxHeight: '70vh', overflowY: 'auto' }}
      >
        <div style={{ padding: 16 }}>
          <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>选择会话</div>
          <List style={{ '--border-top': 'none' } as React.CSSProperties}>
            <List.Item
              key="all"
              onClick={() => {
                setSelectedConversation(undefined);
                setConvPopupVisible(false);
              }}
              extra={selectedConversation === undefined ? <span style={{ color: '#667eea' }}>✓</span> : null}
            >
              全部会话
              <span style={{ color: '#999', fontSize: 12, marginLeft: 8 }}>
                {conversations.reduce((sum, c) => sum + c.count, 0)} 条
              </span>
            </List.Item>
            {conversations.map((conv) => (
              <List.Item
                key={conv.conversation_id}
                onClick={() => {
                  setSelectedConversation(conv.conversation_id);
                  setConvPopupVisible(false);
                }}
                extra={selectedConversation === conv.conversation_id ? <span style={{ color: '#667eea' }}>✓</span> : null}
                description={
                  <span style={{ fontSize: 12, color: '#999' }}>
                    {conv.count} 条记忆 ·{' '}
                    {new Date(conv.latest_ts * 1000).toLocaleDateString()}
                  </span>
                }
              >
                <div className="break-all">{conv.conversation_id}</div>
              </List.Item>
            ))}
          </List>
        </div>
      </Popup>

      {/* 编辑记忆弹层 */}
      <Popup
        visible={editVisible}
        onMaskClick={() => setEditVisible(false)}
        bodyStyle={{ borderTopLeftRadius: 16, borderTopRightRadius: 16 }}
      >
        <div style={{ padding: 16 }}>
          <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>编辑记忆内容</div>
          {editingMemory && (
            <div style={{ fontSize: 12, color: '#999', marginBottom: 8 }}>
              角色：{ROLE_LABEL[editingMemory.metadata.role] || editingMemory.metadata.role} ｜ 时间：
              {new Date(editingMemory.metadata.timestamp * 1000).toLocaleString()}
            </div>
          )}
          <Form form={editForm} layout="vertical" onFinish={handleEditSave}>
            <Form.Item
              name="content"
              rules={[{ required: true, message: '请输入内容' }]}
            >
              <TextArea
                placeholder="记忆内容"
                rows={8}
                style={{ '--font-size': '14px' } as React.CSSProperties}
              />
            </Form.Item>
            <Button block color="primary" size="large" type="submit">
              保存
            </Button>
          </Form>
        </div>
      </Popup>
    </div>
  );
};

export default MemoryManage;
