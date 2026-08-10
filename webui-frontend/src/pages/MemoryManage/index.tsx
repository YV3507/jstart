// webui-frontend/src/pages/MemoryManage/index.tsx
/**
 * 长期记忆管理页面。
 *
 * 功能：
 *  - 会话列表筛选：左侧选择会话后，右侧显示该会话的记忆条目
 *  - 记忆表格：分页展示，支持关键词搜索、角色筛选（user/assistant）
 *  - 编辑/删除：行内操作，弹窗编辑记忆内容
 *  - 自适应滚动高度：使用 useTableHeight Hook
 *
 * 注意：内容预览列仅保留单行省略，无 Tooltip（避免遮挡操作按钮）。
 */

import React, { useState, useEffect, useCallback } from 'react';
import {
  Card,
  Table,
  Tag,
  Button,
  Space,
  Input,
  Select,
  Modal,
  Form,
  Popconfirm,
  Typography,
  Row,
  Col,
  Spin,
  App,
  Tooltip,
  Pagination,
  Tabs,
  Timeline,
} from 'antd';
import {
  SearchOutlined,
  ReloadOutlined,
  EditOutlined,
  DeleteOutlined,
  HistoryOutlined,
} from '@ant-design/icons';
import {
  getConversations,
  getMemoryList,
  getMemoryTimeline,
  deleteMemory,
  updateMemory,
} from '@shared/services/memory';
import type { ConversationInfo, MemoryItem } from '@shared/types';
import { useTableHeight } from '../../hooks/useTableHeight';

const { Text } = Typography;

const ROLE_LABEL: Record<string, string> = {
  user: '用户',
  assistant: '助手',
  summary: '摘要',
};

// =============================================================================
// TimelineView — 时间线视图子组件
// =============================================================================

const TimelineView: React.FC<{ conversationId?: string }> = ({ conversationId }) => {
  const [items, setItems] = useState<any[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [limit, setLimit] = useState(50);
  const { message } = App.useApp();

  const fetchTimeline = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getMemoryTimeline({
        conversation_id: conversationId,
        limit,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch {
      message.error('获取时间线失败');
    } finally {
      setLoading(false);
    }
  }, [conversationId, limit, message]);

  useEffect(() => {
    fetchTimeline();
  }, [fetchTimeline]);

  const colorMap: Record<string, string> = {
    user: 'blue',
    assistant: 'green',
    summary: 'orange',
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexShrink: 0 }}>
        <Space>
          <Text type="secondary">共 {total} 条记忆，按时间降序排列</Text>
          <Select
            value={limit}
            onChange={(v) => setLimit(v)}
            style={{ width: 100 }}
            size="small"
          >
            <Select.Option value={20}>20 条</Select.Option>
            <Select.Option value={50}>50 条</Select.Option>
            <Select.Option value={100}>100 条</Select.Option>
            <Select.Option value={200}>200 条</Select.Option>
          </Select>
        </Space>
        <Button
          icon={<ReloadOutlined />}
          onClick={fetchTimeline}
          loading={loading}
          size="small"
        >
          刷新
        </Button>
      </div>

      <div style={{ height: 'calc(100vh - 260px)', minHeight: 200, overflow: 'auto', paddingRight: 8 }}>
        {loading ? (
          <div style={{ textAlign: 'center', padding: '60px 0' }}><Spin /></div>
        ) : items.length === 0 ? (
          <div style={{ textAlign: 'center', color: '#999', padding: 60 }}>
            {conversationId ? '该会话暂无记忆' : '暂无记忆数据'}
          </div>
        ) : (
          <Timeline
            items={items.map((item) => ({
              color: colorMap[item.role] || 'gray',
              children: (
                <div key={item.id} style={{ marginBottom: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                    <Tag color={colorMap[item.role] || 'default'} style={{ margin: 0, fontSize: 11 }}>
                      {ROLE_LABEL[item.role] || item.role}
                    </Tag>
                    {item.source_type && (
                      <Tag style={{ margin: 0, fontSize: 11 }}>{item.source_type}</Tag>
                    )}
                    <Text style={{ fontSize: 11, color: '#999' }}>{item.date}</Text>
                  </div>
                  <div style={{
                    background: '#f6f8fa',
                    borderRadius: 8,
                    padding: '8px 12px',
                    fontSize: 13,
                    lineHeight: 1.6,
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-all',
                  }}>
                    {item.content}
                  </div>
                </div>
              ),
            }))}
          />
        )}
      </div>
    </div>
  );
};

// =============================================================================
// MemoryManage — 主页面
// =============================================================================

const MemoryManage: React.FC = () => {
  const { message } = App.useApp();

  const [conversations, setConversations] = useState<ConversationInfo[]>([]);
  const [conversationsLoading, setConversationsLoading] = useState(false);
  const [selectedConversation, setSelectedConversation] = useState<string | undefined>(undefined);

  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<MemoryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const [keyword, setKeyword] = useState('');
  const [roleFilter, setRoleFilter] = useState<string | undefined>(undefined);

  const [editModalVisible, setEditModalVisible] = useState(false);
  const [editingMemory, setEditingMemory] = useState<MemoryItem | null>(null);
  const [editForm] = Form.useForm();

  const [expandedRowKeys, setExpandedRowKeys] = useState<readonly React.Key[]>([]);
  const { tableWrapperRef, scrollY } = useTableHeight({ loading, deps: [data] });
  // 请求序号：筛选/翻页/切换会话时丢弃旧响应，避免 stale response 覆盖新数据
  const fetchSeqRef = React.useRef(0);

  const fetchConversations = useCallback(async () => {
    setConversationsLoading(true);
    try {
      const res = await getConversations();
      setConversations(res);
    } catch {
      message.error('获取会话列表失败');
    } finally {
      setConversationsLoading(false);
    }
  }, [message]);

  const fetchMemoryList = useCallback(async () => {
    const seq = ++fetchSeqRef.current;
    setLoading(true);
    try {
      const res = await getMemoryList({
        conversation_id: selectedConversation,
        page,
        page_size: pageSize,
        keyword: keyword || undefined,
        role: roleFilter,
      });
      // 仅最新请求应用结果，避免筛选/翻页/切换会话时旧响应覆盖新数据
      if (seq !== fetchSeqRef.current) return;
      setData(res.items);
      setTotal(res.total);
    } catch {
      if (seq !== fetchSeqRef.current) return;
      message.error('加载记忆失败');
    } finally {
      if (seq === fetchSeqRef.current) setLoading(false);
    }
  }, [selectedConversation, page, keyword, roleFilter, message]);

  useEffect(() => {
    fetchConversations();
  }, [fetchConversations]);

  useEffect(() => {
    fetchMemoryList();
  }, [fetchMemoryList]);

  const handleConversationChange = (convId: string | undefined) => {
    setSelectedConversation(convId);
    setPage(1);
  };

  const handleSearch = useCallback((value: string) => {
    setKeyword(value);
    setPage(1);
  }, []);

  const handleDelete = async (memoryId: string) => {
    try {
      await deleteMemory(memoryId);
      message.success('已删除');
      if (data.length === 1 && page > 1) {
        setPage(page - 1);
      } else {
        fetchMemoryList();
      }
    } catch {
      message.error('删除失败');
    }
  };

  const openEditModal = (item: MemoryItem) => {
    setEditingMemory(item);
    editForm.setFieldsValue({ content: item.content });
    setEditModalVisible(true);
  };

  const handleEditSave = async () => {
    if (!editingMemory) return;
    try {
      const values = await editForm.validateFields();
      await updateMemory(editingMemory.id, values.content);
      message.success('记忆已更新');
      setEditModalVisible(false);
      fetchMemoryList();
    } catch (err: any) {
      if (err.errorFields) return;
      message.error('更新失败');
    }
  };

  const columns = [
    {
      title: '角色',
      dataIndex: ['metadata', 'role'],
      width: 70,
      align: 'center' as const,
      render: (role: string) => {
        const color = role === 'user' ? 'blue' : role === 'assistant' ? 'green' : 'orange';
        const label = role === 'user' ? '用户' : role === 'assistant' ? '助手' : '摘要';
        return <Tag color={color} style={{ fontSize: 11 }}>{label}</Tag>;
      },
    },
    {
      title: '内容预览',
      dataIndex: ['metadata', 'content_preview'],
      render: (text: string) => {
        const safeText = (text || '').replace(/\s+/g, ' ');
        return (
          <span
            style={{
              display: 'block',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {safeText}
          </span>
        );
      },
    },
    {
      title: '时间',
      dataIndex: ['metadata', 'timestamp'],
      width: 135,
      align: 'center' as const,
      render: (ts: number) => {
        if (!ts) return '-';
        const date = new Date(ts * 1000);
        const month = (date.getMonth() + 1).toString().padStart(2, '0');
        const day = date.getDate().toString().padStart(2, '0');
        const hour = date.getHours().toString().padStart(2, '0');
        const minute = date.getMinutes().toString().padStart(2, '0');
        const timeStr = `${month}-${day} ${hour}:${minute}`;
        return (
          <Tooltip title={date.toLocaleString()}>
            <Text style={{ fontSize: 12, whiteSpace: 'nowrap' }}>{timeStr}</Text>
          </Tooltip>
        );
      },
    },
    {
      title: '操作',
      width: 90,
      align: 'center' as const,
      render: (_: any, record: MemoryItem) => (
        <Space size={4}>
          <Tooltip title="编辑">
            <Button
              type="text"
              size="small"
              icon={<EditOutlined />}
              onClick={() => openEditModal(record)}
            />
          </Tooltip>
          <Popconfirm
            title="确认删除该记忆？"
            onConfirm={() => handleDelete(record.id)}
          >
            <Tooltip title="删除">
              <Button type="text" size="small" danger icon={<DeleteOutlined />} />
            </Tooltip>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const expandedRowRender = (record: MemoryItem) => (
    <div style={{ padding: '8px 24px', background: '#fafafa' }}>
      <Text strong>完整内容：</Text>
      <div style={{ whiteSpace: 'pre-wrap', marginTop: 8 }}>{record.content}</div>
    </div>
  );

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <Row gutter={16} style={{ flex: 1, minHeight: 0 }}>
        <Col span={4}>
          <Card
            title="会话列表"
            size="small"
            extra={
              <Button
                type="text"
                icon={<ReloadOutlined />}
                loading={conversationsLoading}
                onClick={fetchConversations}
              />
            }
            style={{ height: '100%' }}
            styles={{ body: { padding: 0, maxHeight: 'calc(100vh - 240px)', overflow: 'auto' } }}
          >
            {conversationsLoading ? (
              <Spin style={{ display: 'block', margin: '20px auto' }} />
            ) : (
              <div>
                <div
                  onClick={() => handleConversationChange(undefined)}
                  style={{
                    padding: '6px 12px',
                    cursor: 'pointer',
                    background: !selectedConversation ? '#e6f7ff' : undefined,
                    borderBottom: '1px solid #f0f0f0',
                    display: 'flex',
                    justifyContent: 'space-between',
                  }}
                >
                  <Text strong style={{ fontSize: 12 }}>全部会话</Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {conversations.reduce((sum, c) => sum + c.count, 0)} 条
                  </Text>
                </div>
                {conversations.map((conv) => (
                  <div
                    key={conv.conversation_id}
                    onClick={() => handleConversationChange(conv.conversation_id)}
                    style={{
                      padding: '6px 12px',
                      cursor: 'pointer',
                      background: selectedConversation === conv.conversation_id ? '#e6f7ff' : undefined,
                      borderBottom: '1px solid #f0f0f0',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <Text style={{ fontSize: 12, wordBreak: 'break-all' }} ellipsis={{ tooltip: conv.conversation_id }}>
                        {conv.conversation_id}
                      </Text>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4 }}>
                      <Text type="secondary" style={{ fontSize: 11 }}>{conv.count} 条记忆</Text>
                      <Text type="secondary" style={{ fontSize: 10 }}>
                        {new Date(conv.latest_ts * 1000).toLocaleDateString()}
                      </Text>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </Col>

        <Col span={20}>
          <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
            <Tabs
              className="memory-tabs"
              items={[
                { key: 'list',
                  label: <span><SearchOutlined /> 列表视图</span>,
                  children: (
                    <div style={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 }}>
                      <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                        <Space wrap>
                          <Input.Search
                            placeholder="搜索记忆内容"
                            allowClear
                            onSearch={handleSearch}
                            style={{ width: 260 }}
                            prefix={<SearchOutlined />}
                          />
                          <Select
                            placeholder="角色筛选"
                            allowClear
                            style={{ width: 120 }}
                            value={roleFilter}
                            onChange={(value) => { setRoleFilter(value); setPage(1); }}
                          >
                            <Select.Option value="user">用户</Select.Option>
                            <Select.Option value="assistant">助手</Select.Option>
                            <Select.Option value="summary">摘要</Select.Option>
                          </Select>
                          <Button icon={<ReloadOutlined />} onClick={() => fetchMemoryList()}>刷新</Button>
                        </Space>
                        <Pagination
                          current={page}
                          total={total}
                          pageSize={pageSize}
                          showSizeChanger={false}
                          showTotal={(total) => `共 ${total} 条`}
                          onChange={(p) => setPage(p)}
                          size="small"
                        />
                      </div>

                      <div ref={tableWrapperRef} style={{ height: 'calc(100vh - 280px)', minHeight: 200, overflow: 'hidden' }}>
                        <Table
                          className="memory-table"
                          loading={loading}
                          dataSource={data}
                          columns={columns}
                          rowKey="id"
                          scroll={{ y: scrollY }}
                          pagination={false}
                          expandable={{
                            expandedRowRender,
                            expandedRowKeys,
                            onExpandedRowsChange: setExpandedRowKeys,
                            rowExpandable: () => true,
                          }}
                          size="small"
                        />
                      </div>
                    </div>
                  ),
                },
                {
                  key: 'timeline',
                  label: <span><HistoryOutlined /> 时间线视图</span>,
                  children: <TimelineView conversationId={selectedConversation} />,
                },
              ]}
              tabBarStyle={{ marginBottom: 12 }}
            />
          </div>
        </Col>
      </Row>

      <Modal
        title="编辑记忆内容"
        open={editModalVisible}
        onCancel={() => setEditModalVisible(false)}
        onOk={handleEditSave}
        okText="保存"
        cancelText="取消"
        width={640}
        destroyOnHidden
      >
        <Form form={editForm} layout="vertical">
          <Form.Item name="content" label="记忆内容" rules={[{ required: true, message: '请输入内容' }]}>
            <Input.TextArea rows={10} style={{ fontFamily: 'monospace', fontSize: 13 }} />
          </Form.Item>
        </Form>
        {editingMemory && (
          <div style={{ marginTop: 8 }}>
            <Text type="secondary">
              角色：{editingMemory.metadata.role} ｜ 时间：{new Date(editingMemory.metadata.timestamp * 1000).toLocaleString()}
            </Text>
          </div>
        )}
      </Modal>
    </div>
  );
};

export default MemoryManage;