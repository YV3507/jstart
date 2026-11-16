// webui-frontend/src/pages/WeChatManage/index.tsx
/**
 * 微信桥接管理页面。
 *
 * 功能：
 *  - 微信连接状态展示：登录状态、连接状态、心跳状态
 *  - 扫码登录：未登录时自动轮询获取二维码，登录后停止轮询
 *  - 操作按钮：断开/重连/重新登录
 *  - FakeQQ 映射查询：输入微信用户 ID 查询对应的伪 QQ 号
 *
 * 注意：二维码轮询使用 useRef 管理 interval，组件卸载时清除定时器。
 */

import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Card, Tag, Button, Spin, Space, App, Row, Col, Statistic, Typography, QRCode, Input } from 'antd';
import {
  WechatOutlined,
  ReloadOutlined,
  DisconnectOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { getWeChatStatus, getWeChatQrcode, disconnectWeChat, reconnectWeChat, reloginWeChat, calcFakeQq } from '@shared/services/wechat';
import type { WeChatStatus } from '@shared/services/wechat';
import { getProtocols } from '@shared/services/status';
import type { ProtocolStatus } from '@shared/types';

const { Text } = Typography;

/**
 * 状态指示灯徽章组件。
 * 显示绿/红圆点 + 标签 + 正常/异常文字。
 */
const StatBadge: React.FC<{ ok: boolean; label: string }> = ({ ok, label }) => (
  <span style={{ fontSize: 13, display: 'flex', alignItems: 'center', gap: 4 }}>
    <span style={{
      width: 8, height: 8, borderRadius: '50%',
      background: ok ? '#52c41a' : '#ff4d4f',
      display: 'inline-block',
    }} />
    {label}
    <span style={{ color: ok ? '#52c41a' : '#ff4d4f' }}>{ok ? '正常' : '异常'}</span>
  </span>
);

const WeChatManage: React.FC = () => {
  const [status, setStatus] = useState<WeChatStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [qrcodeUrl, setQrcodeUrl] = useState<string | null>(null);
  const qrPollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const [fakeQqInput, setFakeQqInput] = useState('');
  const [fakeQqResult, setFakeQqResult] = useState<{ fake_qq: number; wx_user_id: string } | null>(null);
  const [fakeQqLoading, setFakeQqLoading] = useState(false);
  const [protocols, setProtocols] = useState<ProtocolStatus[]>([]);
  const { message } = App.useApp();

  const stopQrPoll = useCallback(() => {
    if (qrPollRef.current) {
      clearInterval(qrPollRef.current);
      qrPollRef.current = null;
    }
  }, []);

  const startQrPoll = useCallback(() => {
    stopQrPoll();
    setQrcodeUrl(null);
    qrPollRef.current = setInterval(async () => {
      try {
        const resp = await getWeChatQrcode();
        if (resp.logged_in) {
          // 已登录：无需继续扫码轮询，立即停止
          stopQrPoll();
          return;
        }
        if (resp.qr_available && resp.qr_url && resp.qr_url.trim()) {
          setQrcodeUrl(resp.qr_url.trim());
          stopQrPoll();
        }
      } catch {
      }
    }, 2000);
  }, [stopQrPoll]);

  const fetchStatus = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getWeChatStatus();
      setStatus(data);
    } catch {
      setStatus(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
    return () => stopQrPoll();
  }, [fetchStatus, stopQrPoll]);

  // 协议监测：三协议在线状态轻量轮询（15s）
  useEffect(() => {
    let disposed = false;
    const fetchProtocols = async () => {
      try {
        const res = await getProtocols();
        if (!disposed) setProtocols(res.protocols || []);
      } catch {
        // 协议状态获取失败不阻塞微信管理主流程
      }
    };
    void fetchProtocols();
    const timer = setInterval(() => void fetchProtocols(), 15000);
    return () => {
      disposed = true;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (status && !status.logged_in) {
      startQrPoll();
    } else {
      // 已登录（或登录状态未知）：停止二维码轮询，避免登录成功后无限空转
      stopQrPoll();
    }
  }, [status, startQrPoll, stopQrPoll]);

  const handleDisconnect = async () => {
    setActionLoading('disconnect');
    try {
      const res = await disconnectWeChat();
      message.success(res.message);
      await fetchStatus();
    } catch (err: any) {
      message.error(err.response?.data?.detail || '断开失败');
    } finally {
      setActionLoading(null);
    }
  };

  const handleReconnect = async () => {
    setActionLoading('reconnect');
    try {
      const res = await reconnectWeChat();
      message.success(res.message);
      await fetchStatus();
      // 仅未登录时才启动扫码轮询；重连成功恢复登录则无需轮询
      if (!res.logged_in) startQrPoll();
    } catch (err: any) {
      message.error(err.response?.data?.detail || '重连失败');
      setActionLoading(null);
    } finally {
      setActionLoading(null);
    }
  };

  const handleRelogin = async () => {
    setActionLoading('relogin');
    try {
      const res = await reloginWeChat();
      message.success(res.message);
      await fetchStatus();
      // 仅未登录时才启动扫码轮询
      if (!res.logged_in) startQrPoll();
    } catch (err: any) {
      message.error(err.response?.data?.detail || '强制登录失败');
      setActionLoading(null);
    } finally {
      setActionLoading(null);
    }
  };

  const handleCalcFakeQq = async () => {
    if (!fakeQqInput.trim()) return;
    setFakeQqLoading(true);
    setFakeQqResult(null);
    try {
      const res = await calcFakeQq(fakeQqInput.trim());
      setFakeQqResult(res);
    } catch (err: any) {
      message.error(err.response?.data?.detail || '计算失败');
    } finally {
      setFakeQqLoading(false);
    }
  };

  if (loading) {
    return <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />;
  }

  if (!status) {
    return (
      <div style={{ textAlign: 'center', marginTop: 80 }}>
        <Text type="secondary">微信桥接模块未启用或后端未返回数据。</Text>
        <Button onClick={fetchStatus} style={{ marginTop: 16 }}>重试</Button>
      </div>
    );
  }

  return (
    <div>
      <Card title="协议监测" size="small" style={{ marginBottom: 24 }}>
        {protocols.length === 0 ? (
          <Text type="secondary">暂无协议状态数据</Text>
        ) : (
          <Row gutter={16}>
            {protocols.map((item) => (
              <Col xs={24} md={8} key={item.key} style={{ marginBottom: 8 }}>
                <Space direction="vertical" size={4} style={{ width: '100%' }}>
                  <Space>
                    <Text strong>{item.label}</Text>
                    <Tag color={item.online ? 'green' : item.enabled ? 'red' : 'default'}>
                      {item.online ? '在线' : item.enabled ? '离线' : '未启用'}
                    </Tag>
                  </Space>
                  {item.self_id ? (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      账号：{item.self_id}
                    </Text>
                  ) : null}
                  {item.detail && Object.keys(item.detail).length > 0 ? (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {Object.entries(item.detail)
                        .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`)
                        .join(' · ')}
                    </Text>
                  ) : null}
                </Space>
              </Col>
            ))}
          </Row>
        )}
      </Card>

      <Row gutter={16} style={{ marginBottom: 24 }}>
        <Col span={6}>
          <Card>
            <Statistic
              title="桥接状态"
              value={status.enabled ? '已启用' : '未启用'}
              valueStyle={{ color: status.enabled ? '#52c41a' : '#ff4d4f' }}
              prefix={<WechatOutlined />}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic
              title="登录状态"
              value={status.logged_in ? '已登录' : '未登录'}
              valueStyle={{ color: status.logged_in ? '#52c41a' : '#faad14' }}
              prefix={status.logged_in ? <CheckCircleOutlined /> : <CloseCircleOutlined />}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic
              title="SDK 运行"
              value={status.bot_online ? '运行中' : '已停止'}
              valueStyle={{ color: status.bot_online ? '#52c41a' : '#ff4d4f' }}
              prefix={status.bot_online ? <CheckCircleOutlined /> : <CloseCircleOutlined />}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="机器人 ID" value={status.self_id} prefix={<WechatOutlined />} />
          </Card>
        </Col>
      </Row>

      <Row gutter={16} style={{ marginBottom: 24 }}>
        <Col span={6}>
          <Card>
            <Statistic
              title="降级模式"
              value={status.degrade_mode === 'normal' ? '正常' : '仅文本'}
              suffix={
                <Tag color={status.degrade_mode === 'normal' ? 'green' : 'orange'}>
                  {status.degrade_mode}
                </Tag>
              }
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="消息限流" value={status.rate_limit} suffix="条/分钟" />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="用户总数" value={status.user_count} prefix={<UserOutlined />} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic
              title="用户活跃度"
              value={`${status.active_users} / ${status.expired_users} / ${status.passive_users}`}
              suffix={<span style={{ fontSize: 12 }}>活跃/超时/被动</span>}
              valueStyle={{ fontSize: 20 }}
            />
          </Card>
        </Col>
        <Col span={4}>
          <Card>
            <Statistic
              title="消息统计"
              value={status.message_count}
              suffix={
                <span style={{ fontSize: 12 }}>
                  {status.last_message_ago != null
                    ? status.last_message_ago < 60
                      ? `${status.last_message_ago.toFixed(0)}秒前`
                      : status.last_message_ago < 3600
                        ? `${(status.last_message_ago / 60).toFixed(0)}分钟前`
                        : `${(status.last_message_ago / 3600).toFixed(0)}小时前`
                    : '无'}
                </span>
              }
              prefix={
                <span style={{
                  width: 8, height: 8, borderRadius: '50%',
                  background: status.start_completed ? '#52c41a' : '#faad14',
                  display: 'inline-block',
                  marginRight: 4,
                }} />
              }
            />
          </Card>
        </Col>
        <Col span={4}>
          <Card>
            <Statistic
              title="回调状态"
              value={`${status.callback_success_count} / ${status.callback_error_count}`}
              suffix={<span style={{ fontSize: 12 }}>成功/失败</span>}
              valueStyle={{ fontSize: 20 }}
            />
          </Card>
        </Col>
      </Row>

      <Row gutter={16} style={{ marginBottom: 24 }}>
        <Col span={24}>
          <Card title="连接管理" size="small" styles={{ body: { padding: '16px 24px' } }}>
            <Row gutter={24} align="middle">
              <Col flex="auto">
                <Space size={24} wrap>
                  <StatBadge ok={status.logged_in} label="登录" />
                  <StatBadge ok={status.bot_online} label="SDK" />
                  <StatBadge ok={status.heartbeat_alive} label="心跳" />
                  <StatBadge ok={status.heartbeat_task_running} label="心跳任务" />
                  <StatBadge ok={status.cred_exists} label="凭证" />
                  <StatBadge ok={status.start_completed} label="就绪" />
                  <StatBadge ok={status.callback_registered} label="回调" />
                </Space>
                {status.login_error && (
                  <div style={{ marginTop: 8, color: '#ff4d4f', fontSize: 13 }}>
                    <CloseCircleOutlined style={{ marginRight: 4 }} />
                    {status.login_error}
                  </div>
                )}
                {status.callback_last_error && (
                  <div style={{ marginTop: 4, color: '#faad14', fontSize: 13 }}>
                    回调错误: {status.callback_last_error}
                  </div>
                )}
              </Col>
              <Col>
                <Space>
                  <Button
                    icon={<DisconnectOutlined />}
                    onClick={handleDisconnect}
                    loading={actionLoading === 'disconnect'}
                    disabled={!status.logged_in || actionLoading !== null}
                    danger
                  >
                    断开连接
                  </Button>
                  <Button
                    icon={<ReloadOutlined />}
                    onClick={handleReconnect}
                    loading={actionLoading === 'reconnect'}
                    disabled={actionLoading !== null}
                    type="primary"
                  >
                    重新连接
                  </Button>
                  <Button
                    icon={<CloseCircleOutlined />}
                    onClick={handleRelogin}
                    loading={actionLoading === 'relogin'}
                    disabled={actionLoading !== null}
                    type="primary"
                    danger
                  >
                    强制重新登录
                  </Button>
                </Space>
              </Col>
            </Row>
            {qrcodeUrl && (
              <Row justify="center" style={{ marginTop: 16 }}>
                <Col style={{ textAlign: 'center' }}>
                  <Text type="secondary" style={{ display: 'block', marginBottom: 8 }}>
                    请使用微信扫描下方二维码登录
                  </Text>
                  <QRCode value={qrcodeUrl} size={200} />
                </Col>
              </Row>
            )}
          </Card>
        </Col>
      </Row>

      {status.known_users && status.known_users.length > 0 && (
        <Card title="已知用户映射" size="small" style={{ marginBottom: 24 }} styles={{ body: { padding: 0, maxHeight: 300, overflowY: 'auto' } }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ background: '#fafafa', borderBottom: '1px solid #f0f0f0' }}>
                <th style={{ padding: '8px 16px', textAlign: 'left', fontWeight: 600, fontSize: 13 }}>微信用户 ID</th>
                <th style={{ padding: '8px 16px', textAlign: 'left', fontWeight: 600, fontSize: 13 }}>伪 QQ 号</th>
              </tr>
            </thead>
            <tbody>
              {status.known_users.map((u, i) => (
                <tr key={u.wx_user_id} style={{ borderBottom: i < status.known_users.length - 1 ? '1px solid #f0f0f0' : 'none' }}>
                  <td style={{ padding: '8px 16px', fontSize: 13 }}>{u.wx_user_id}</td>
                  <td style={{ padding: '8px 16px', fontSize: 13 }}>
                    <Tag color="blue">{u.user_id ?? String(u.fake_qq)}</Tag>
                    <span style={{ fontSize: 12, color: '#888', marginLeft: 8 }}>
                      可填入 ALLOWED_FRIEND_IDS、ADMIN_IDS
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <Card title="伪 QQ 号计算器" size="small" style={{ marginBottom: 24 }}>
        <Row gutter={16} align="middle">
          <Col flex="auto">
            <Input
              placeholder="输入微信原始 wx_user_id..."
              value={fakeQqInput}
              onChange={(e) => setFakeQqInput(e.target.value)}
              onPressEnter={handleCalcFakeQq}
            />
          </Col>
          <Col>
            <Button type="primary" onClick={handleCalcFakeQq} loading={fakeQqLoading}>
              计算
            </Button>
          </Col>
        </Row>
        {fakeQqResult && (
          <Row gutter={24} style={{ marginTop: 16 }}>
            <Col span={8}>
              <Statistic title="微信用户 ID" value={fakeQqResult.wx_user_id} valueStyle={{ fontSize: 18 }} />
            </Col>
            <Col span={8}>
              <Statistic title="伪 QQ 号" value={fakeQqResult.fake_qq} valueStyle={{ fontSize: 18, color: '#667eea' }} />
            </Col>
            <Col span={8}>
              <Text type="secondary" style={{ fontSize: 12 }}>
                此结果可填入 ALLOWED_FRIEND_IDS、ADMIN_IDS 等配置项
              </Text>
            </Col>
          </Row>
        )}
      </Card>
    </div>
  );
};

export default WeChatManage;
