// webui-mobile/src/pages/WeChatManage/index.tsx
/**
 * 微信桥接管理（移动端版）
 * - 状态摘要（桥接/登录/SDK/伪QQ 等）
 * - 连接管理：状态指示灯 + 断开/重连/强制重新登录
 * - 未登录时自动轮询二维码（2 秒），获取后停止
 * - 已知用户映射列表 + 伪 QQ 号计算器
 */

import React, { useEffect, useState, useCallback, useRef } from 'react';
import {
  Card,
  Tag,
  Button,
  SpinLoading,
  Toast,
  List,
  Input,
} from 'antd-mobile';
import { QRCodeSVG } from 'qrcode.react';
import {
  getWeChatStatus,
  getWeChatQrcode,
  disconnectWeChat,
  reconnectWeChat,
  reloginWeChat,
  calcFakeQq,
} from '@shared/services/wechat';
import type { WeChatStatus } from '@shared/services/wechat';
import { getProtocols } from '@shared/services/status';
import type { ProtocolStatus } from '@shared/types';

/** 状态指示灯徽章 */
const StatBadge: React.FC<{ ok: boolean; label: string }> = ({ ok, label }) => (
  <span style={{ fontSize: 13, display: 'flex', alignItems: 'center', gap: 4 }}>
    <span
      style={{
        width: 8,
        height: 8,
        borderRadius: '50%',
        background: ok ? '#52c41a' : '#ff4d4f',
        display: 'inline-block',
      }}
    />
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
        // 忽略轮询中的临时错误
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
        // 协议状态失败不阻塞微信管理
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

  const runAction = async (action: string, fn: () => Promise<any>, thenStartQr = false) => {
    setActionLoading(action);
    try {
      const res = await fn();
      Toast.show({ icon: 'success', content: res.message });
      await fetchStatus();
      // 仅未登录时才启动扫码轮询（重连/重登成功恢复登录则无需轮询）
      if (thenStartQr && !res.logged_in) startQrPoll();
    } catch (err: any) {
      Toast.show({ icon: 'fail', content: err.response?.data?.detail || '操作失败' });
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
      Toast.show({ icon: 'fail', content: err.response?.data?.detail || '计算失败' });
    } finally {
      setFakeQqLoading(false);
    }
  };

  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: 80 }}>
        <SpinLoading />
      </div>
    );
  }

  if (!status) {
    return (
      <div style={{ textAlign: 'center', padding: 60 }}>
        <div style={{ color: '#999', fontSize: 14 }}>微信桥接模块未启用或后端未返回数据</div>
        <Button color="primary" fill="outline" style={{ marginTop: 16 }} onClick={fetchStatus}>
          重试
        </Button>
      </div>
    );
  }

  const summaryItems = [
    { label: '桥接状态', value: status.enabled ? '已启用' : '未启用', ok: status.enabled },
    { label: '登录状态', value: status.logged_in ? '已登录' : '未登录', ok: status.logged_in },
    { label: 'SDK 运行', value: status.bot_online ? '运行中' : '已停止', ok: status.bot_online },
    { label: '机器人 ID', value: String(status.self_id), ok: true },
  ];

  const metricItems = [
    { label: '降级模式', value: status.degrade_mode === 'normal' ? '正常' : '仅文本', ok: status.degrade_mode === 'normal' },
    { label: '消息限流', value: `${status.rate_limit} 条/分`, ok: true },
    { label: '用户总数', value: String(status.user_count), ok: true },
    { label: '活跃/超时/被动', value: `${status.active_users}/${status.expired_users}/${status.passive_users}`, ok: true },
    { label: '消息统计', value: String(status.message_count), ok: true },
    { label: '回调 成功/失败', value: `${status.callback_success_count}/${status.callback_error_count}`, ok: status.callback_error_count === 0 },
  ];

  return (
    <div className="page-container">
      {/* 协议监测：OneBot / 微信 / 官方 QQ Bot 三协议在线状态 */}
      <Card title="协议监测" className="card-gap">
        {protocols.length === 0 ? (
          <div style={{ color: '#999', fontSize: 13 }}>暂无协议状态数据</div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {protocols.map((item) => (
              <div
                key={item.key}
                style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}
              >
                <span style={{ fontSize: 14 }}>{item.label}</span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  {item.self_id ? (
                    <span style={{ fontSize: 11, color: '#999' }}>{item.self_id}</span>
                  ) : null}
                  <Tag
                    color={item.online ? 'success' : item.enabled ? 'danger' : 'default'}
                    fill="outline"
                  >
                    {item.online ? '在线' : item.enabled ? '离线' : '未启用'}
                  </Tag>
                </span>
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* 状态摘要 */}
      <Card title="状态摘要" className="card-gap">
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
          {summaryItems.map((item) => (
            <div key={item.label}>
              <div style={{ fontSize: 12, color: '#999' }}>{item.label}</div>
              <div style={{ fontSize: 17, fontWeight: 600, color: item.ok ? '#52c41a' : '#ff4d4f' }}>
                {item.value}
              </div>
            </div>
          ))}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginTop: 14, borderTop: '1px solid #f5f5f5', paddingTop: 12 }}>
          {metricItems.map((item) => (
            <div key={item.label}>
              <div style={{ fontSize: 11, color: '#999' }}>{item.label}</div>
              <div style={{ fontSize: 14, fontWeight: 500, color: item.ok ? '#333' : '#ff4d4f' }}>
                {item.value}
              </div>
            </div>
          ))}
        </div>
        {status.last_message_ago != null && (
          <div style={{ fontSize: 11, color: '#bbb', marginTop: 8 }}>
            最近消息：
            {status.last_message_ago < 60
              ? `${status.last_message_ago.toFixed(0)} 秒前`
              : status.last_message_ago < 3600
                ? `${(status.last_message_ago / 60).toFixed(0)} 分钟前`
                : `${(status.last_message_ago / 3600).toFixed(0)} 小时前`}
          </div>
        )}
      </Card>

      {/* 连接管理 */}
      <Card title="连接管理" className="card-gap">
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
          <StatBadge ok={status.logged_in} label="登录" />
          <StatBadge ok={status.bot_online} label="SDK" />
          <StatBadge ok={status.heartbeat_alive} label="心跳" />
          <StatBadge ok={status.heartbeat_task_running} label="心跳任务" />
          <StatBadge ok={status.cred_exists} label="凭证" />
          <StatBadge ok={status.start_completed} label="就绪" />
          <StatBadge ok={status.callback_registered} label="回调" />
        </div>
        {status.login_error && (
          <div style={{ marginTop: 10, color: '#ff4d4f', fontSize: 13 }}>{status.login_error}</div>
        )}
        {status.callback_last_error && (
          <div style={{ marginTop: 6, color: '#faad14', fontSize: 13 }}>
            回调错误: {status.callback_last_error}
          </div>
        )}

        <div style={{ display: 'flex', gap: 8, marginTop: 14 }}>
          <Button
            block
            size="small"
            color="danger"
            fill="outline"
            loading={actionLoading === 'disconnect'}
            disabled={!status.logged_in || actionLoading !== null}
            onClick={() => runAction('disconnect', disconnectWeChat)}
          >
            断开连接
          </Button>
          <Button
            block
            size="small"
            color="primary"
            loading={actionLoading === 'reconnect'}
            disabled={actionLoading !== null}
            onClick={() => runAction('reconnect', reconnectWeChat, true)}
          >
            重新连接
          </Button>
          <Button
            block
            size="small"
            color="danger"
            loading={actionLoading === 'relogin'}
            disabled={actionLoading !== null}
            onClick={() => runAction('relogin', reloginWeChat, true)}
          >
            强制重新登录
          </Button>
        </div>

        {/* 二维码 */}
        {qrcodeUrl && (
          <div style={{ textAlign: 'center', marginTop: 16 }}>
            <div style={{ fontSize: 13, color: '#999', marginBottom: 8 }}>
              请使用微信扫描下方二维码登录
            </div>
            <div
              style={{
                display: 'inline-block',
                background: '#fff',
                padding: 12,
                borderRadius: 8,
              }}
            >
              <QRCodeSVG value={qrcodeUrl} size={200} />
            </div>
            <div style={{ fontSize: 11, color: '#bbb', marginTop: 8 }} className="break-all">
              {qrcodeUrl}
            </div>
          </div>
        )}
      </Card>

      {/* 已知用户映射 */}
      {status.known_users && status.known_users.length > 0 && (
        <Card title="已知用户映射" className="card-gap">
          <List style={{ '--border-top': 'none' } as React.CSSProperties}>
            {status.known_users.map((u) => (
              <List.Item
                key={u.wx_user_id}
                description={
                  <span style={{ fontSize: 11, color: '#999' }}>
                    可填入 ALLOWED_FRIEND_IDS、ADMIN_IDS
                  </span>
                }
                extra={<Tag color="primary" fill="outline">{u.user_id ?? String(u.fake_qq)}</Tag>}
              >
                <div className="break-all" style={{ fontSize: 14 }}>{u.wx_user_id}</div>
              </List.Item>
            ))}
          </List>
        </Card>
      )}

      {/* 伪 QQ 号计算器 */}
      <Card title="伪 QQ 号计算器" className="card-gap">
        <div style={{ display: 'flex', gap: 8 }}>
          <div style={{ flex: 1 }}>
            <Input
              placeholder="输入微信原始 wx_user_id"
              value={fakeQqInput}
              onChange={(val) => setFakeQqInput(val)}
              onEnterPress={handleCalcFakeQq}
              clearable
            />
          </div>
          <Button
            color="primary"
            size="small"
            loading={fakeQqLoading}
            onClick={handleCalcFakeQq}
            style={{ flexShrink: 0 }}
          >
            计算
          </Button>
        </div>
        {fakeQqResult && (
          <div
            style={{
              marginTop: 14,
              background: '#f6f8fa',
              borderRadius: 8,
              padding: '12px 14px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
            }}
          >
            <div>
              <div style={{ fontSize: 11, color: '#999' }}>微信用户 ID</div>
              <div className="break-all" style={{ fontSize: 14 }}>{fakeQqResult.wx_user_id}</div>
            </div>
            <div style={{ textAlign: 'right' }}>
              <div style={{ fontSize: 11, color: '#999' }}>伪 QQ 号</div>
              <div style={{ fontSize: 20, fontWeight: 700, color: '#667eea' }}>
                {fakeQqResult.fake_qq}
              </div>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
};

export default WeChatManage;
