// webui-frontend/src/pages/ConnectionTest/panels/WebSocketTestPanel.tsx
/**
 * WebSocket 调试面板（P3 二期）
 * - 参考 NapCat display_card/ws_client + use-websocket-debug 的交互模型
 * - 浏览器直连任意 WS 端点：WebSocket 无浏览器同源限制，无需后端中转，天然规避 SSRF
 * - 功能：连接/断开、access_token 鉴权参数、发送 JSON/文本、消息历史（≤200 条）、状态展示
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Form,
  Input,
  Button,
  Card,
  Typography,
  Tag,
  Space,
  Empty,
  Divider,
} from 'antd';
import {
  ApiOutlined,
  ClearOutlined,
  DisconnectOutlined,
  SendOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import TestPanelLayout from '../../../components/TestPanelLayout';

const { Text } = Typography;
const { TextArea } = Input;

type ConnStatus = 'idle' | 'connecting' | 'open' | 'closed' | 'error';

interface WsMessage {
  id: number;
  direction: 'send' | 'recv' | 'info' | 'error';
  time: string;
  content: string;
}

const STATUS_META: Record<ConnStatus, { label: string; color: string }> = {
  idle: { label: '未连接', color: 'default' },
  connecting: { label: '连接中…', color: 'processing' },
  open: { label: '已连接', color: 'success' },
  closed: { label: '已断开', color: 'default' },
  error: { label: '连接失败', color: 'error' },
};

const WebSocketTestPanel: React.FC = () => {
  const [form] = Form.useForm();
  const [status, setStatus] = useState<ConnStatus>('idle');
  const [history, setHistory] = useState<WsMessage[]>([]);
  const wsRef = useRef<WebSocket | null>(null);
  const idRef = useRef(0);
  const listRef = useRef<HTMLDivElement>(null);

  const pushMessage = useCallback(
    (direction: WsMessage['direction'], content: string) => {
      idRef.current += 1;
      const msg: WsMessage = {
        id: idRef.current,
        direction,
        time: new Date().toLocaleTimeString(),
        content,
      };
      setHistory((prev) => {
        const next = [...prev, msg];
        return next.length > 200 ? next.slice(next.length - 200) : next;
      });
    },
    [],
  );

  const cleanup = useCallback(() => {
    const ws = wsRef.current;
    if (ws) {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onclose = null;
      ws.onerror = null;
      ws.close();
      wsRef.current = null;
    }
  }, []);

  const handleConnect = useCallback(async () => {
    let values;
    try {
      values = await form.validateFields();
    } catch {
      // 表单校验失败：antd 已在表单上就地显示错误，无需额外处理
      return;
    }
    const url = values.url.trim();
    if (!url) return;
    cleanup();
    setStatus('connecting');
    setHistory([]);
    // access_token 以 query 参数注入（参考 NapCat use-websocket-debug）
    const token = (values.token || '').trim();
    const wsUrl = token
      ? url + (url.includes('?') ? '&' : '?') + `access_token=${encodeURIComponent(token)}`
      : url;
    try {
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;
      ws.onopen = () => {
        setStatus('open');
        pushMessage('info', `已连接 ${url}`);
      };
      ws.onmessage = (ev) => {
        let content: string = ev.data;
        try {
          content = JSON.stringify(JSON.parse(ev.data), null, 2);
        } catch {
          // 非 JSON 文本原样展示
        }
        pushMessage('recv', content);
      };
      ws.onclose = () => {
        setStatus('closed');
        pushMessage('info', '连接已关闭');
        wsRef.current = null;
      };
      ws.onerror = () => {
        setStatus('error');
        pushMessage('error', '连接出错，请检查地址与网络');
      };
    } catch (e: any) {
      setStatus('error');
      pushMessage('error', `无法创建连接: ${e.message}`);
    }
  }, [cleanup, form, pushMessage]);

  const handleDisconnect = useCallback(() => {
    cleanup();
    setStatus('closed');
    pushMessage('info', '已手动断开');
  }, [cleanup, pushMessage]);

  const handleSend = useCallback(async () => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      pushMessage('error', '请先建立连接');
      return;
    }
    let values;
    try {
      values = await form.validateFields(['sendText']);
    } catch {
      // 表单校验失败：静默
      return;
    }
    const text = (values.sendText || '').trim();
    if (!text) return;
    // 尝试解析为 JSON 后原样发送，否则按文本发送
    let payload: string = text;
    try {
      payload = JSON.stringify(JSON.parse(text));
    } catch {
      // 保持文本
    }
    ws.send(payload);
    pushMessage('send', payload);
    form.setFieldsValue({ sendText: '' });
  }, [form, pushMessage]);

  // 卸载时清理连接
  useEffect(() => cleanup, [cleanup]);

  // 新消息自动滚动到底部
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [history]);

  const statusMeta = STATUS_META[status];

  return (
    <TestPanelLayout
      left={
        <Card bordered={false} style={{ background: '#fafafa' }}>
          <Form form={form} layout="vertical" initialValues={{ token: '' }}>
            <Form.Item
              name="url"
              label="WebSocket 地址"
              rules={[
                { required: true, message: '请输入 ws:// 或 wss:// 地址' },
                {
                  validator: (_, v) =>
                    !v || /^wss?:\/\/.+/.test(v.trim())
                      ? Promise.resolve()
                      : Promise.reject(new Error('必须以 ws:// 或 wss:// 开头')),
                },
              ]}
            >
              <Input placeholder="wss://example.com/ws" prefix={<ApiOutlined />} />
            </Form.Item>
            <Form.Item
              name="token"
              label="鉴权 Token（可选，以 access_token 查询参数注入）"
            >
              <Input placeholder="留空则不带 token" />
            </Form.Item>

            <Space>
              {status === 'open' ? (
                <Button danger icon={<DisconnectOutlined />} onClick={handleDisconnect}>
                  断开
                </Button>
              ) : (
                <Button
                  type="primary"
                  icon={<ThunderboltOutlined />}
                  loading={status === 'connecting'}
                  onClick={handleConnect}
                >
                  连接
                </Button>
              )}
              <Button
                icon={<ClearOutlined />}
                onClick={() => setHistory([])}
                disabled={history.length === 0}
              >
                清空
              </Button>
            </Space>

            <Divider style={{ margin: '16px 0' }} />

            <Form.Item name="sendText" label="发送消息（JSON 或文本）">
              <TextArea rows={4} style={{ fontFamily: 'monospace', fontSize: 12 }} />
            </Form.Item>
            <Button
              type="primary"
              ghost
              icon={<SendOutlined />}
              onClick={handleSend}
              disabled={status !== 'open'}
              block
            >
              发送
            </Button>
          </Form>
        </Card>
      }
      right={
        <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
          <div style={{ marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Text strong>消息流</Text>
            <Tag color={statusMeta.color}>{statusMeta.label}</Tag>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {history.length} 条（上限 200）
            </Text>
          </div>
          <div
            ref={listRef}
            style={{
              flex: 1,
              overflowY: 'auto',
              background: '#1e1e2f',
              borderRadius: 8,
              padding: 12,
              fontFamily: 'monospace',
              fontSize: 12,
              maxHeight: 'calc(100vh - 400px)',
            }}
          >
            {history.length === 0 ? (
              <Empty
                description="暂无消息，连接后在此查看收发帧"
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                style={{ color: '#999', padding: '40px 0' }}
              />
            ) : (
              history.map((m) => (
                <div key={m.id} style={{ marginBottom: 8 }}>
                  <span style={{ color: '#888', marginRight: 8 }}>[{m.time}]</span>
                  <span
                    style={{
                      color:
                        m.direction === 'send'
                          ? '#7ee787'
                          : m.direction === 'recv'
                            ? '#79c0ff'
                            : m.direction === 'error'
                              ? '#ff7b72'
                              : '#e6edf3',
                    }}
                  >
                    {m.direction === 'send'
                      ? '→ 发送'
                      : m.direction === 'recv'
                        ? '← 接收'
                        : m.direction}
                  </span>
                  <pre
                    style={{
                      margin: '4px 0 0 0',
                      whiteSpace: 'pre-wrap',
                      wordBreak: 'break-all',
                      color: '#e6edf3',
                    }}
                  >
                    {m.content}
                  </pre>
                </div>
              ))
            )}
          </div>
        </div>
      }
    />
  );
};

export default WebSocketTestPanel;
