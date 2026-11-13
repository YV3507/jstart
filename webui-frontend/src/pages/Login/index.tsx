// webui-frontend/src/pages/Login/index.tsx
/**
 * 管理员登录页
 * - 使用普通 Input 输入 WebUI 账号（WEBUI_USERNAME，与平台账号无关）
 * - 保持 App.useApp() 获取 message 实例
 */

import React, { useState } from 'react';
import { Form, Input, Button, Card, Typography, App } from 'antd';
import { UserOutlined, LockOutlined, QrcodeOutlined } from '@ant-design/icons';
import { QRCodeSVG } from 'qrcode.react';
import { useNavigate } from 'react-router-dom';
import { login } from '@shared/services/auth';

const { Text } = Typography;

const Login: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();
  const { message } = App.useApp();

  const onFinish = async (values: { username: string; password: string }) => {
    setLoading(true);
    try {
      const username = values.username.trim();
      if (!username) {
        message.error('请输入 WebUI 账号');
        setLoading(false);
        return;
      }
      const res = await login(username, values.password);
      localStorage.setItem('token', res.access_token);
      message.success('登录成功');
      navigate('/');
    } catch (error: any) {
      const detail = error.response?.data?.detail || '登录失败';
      message.error(error.response?.status === 429
        ? '登录尝试过于频繁，请稍后再试'
        : detail + '。连续失败多次可能被暂时限制');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{
      height: '100vh',
      background: 'linear-gradient(135deg, #0f0c29 0%, #302b63 50%, #24243e 100%)',
      display: 'flex',
      justifyContent: 'center',
      alignItems: 'center',
      position: 'relative',
      overflow: 'hidden',
    }}>
      <div style={{
        position: 'absolute',
        width: '60%',
        height: '60%',
        background: 'radial-gradient(circle, rgba(120,119,198,0.3) 0%, rgba(0,0,0,0) 70%)',
        top: '20%',
        left: '20%',
        pointerEvents: 'none',
      }} />
      <Card
        style={{
          width: 440,
          borderRadius: 24,
          background: 'rgba(255,255,255,0.1)',
          backdropFilter: 'blur(12px)',
          border: '1px solid rgba(255,255,255,0.2)',
          boxShadow: '0 25px 45px rgba(0,0,0,0.2)',
        }}
        styles={{ body: { padding: '32px 40px' } }}
      >
        <div style={{ textAlign: 'center', marginBottom: 32 }}>
          <div
            style={{
              width: 108,
              height: 108,
              margin: '0 auto',
              borderRadius: 24,
              background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              overflow: 'hidden',
            }}
          >
            <img
              src="/For_Login.png"
              alt="logo"
              style={{ width: '100%', height: '100%', objectFit: 'cover' }}
            />
          </div>
          <h2 style={{ marginTop: 16, marginBottom: 0, color: '#fff', fontSize: 24 }}>
            Jia's Bedroom
          </h2>
          <div style={{ color: 'rgba(255,255,255,0.7)', fontSize: 14 }}>只有家长能进哦</div>
        </div>
        <Form
          name="login"
          onFinish={onFinish}
          size="large"
        >
          <Form.Item
            name="username"
            rules={[{ required: true, message: '请输入 WebUI 账号' }]}
          >
            <Input
              autoComplete="username"
              prefix={<UserOutlined style={{ color: 'rgba(255,255,255,0.5)' }} />}
              placeholder="WebUI 账号"
              style={{
                background: 'rgba(255,255,255,0.1)',
                border: '1px solid rgba(255,255,255,0.2)',
                borderRadius: 12,
                color: '#fff',
              }}
            />
          </Form.Item>
          <Form.Item
            name="password"
            rules={[{ required: true, message: '请输入登录密码' }]}
          >
            <Input.Password
              autoComplete="current-password"
              prefix={<LockOutlined style={{ color: 'rgba(255,255,255,0.5)' }} />}
              placeholder="登录密码"
              style={{
                background: 'rgba(255,255,255,0.1)',
                border: '1px solid rgba(255,255,255,0.2)',
                borderRadius: 12,
                color: '#fff',
              }}
            />
          </Form.Item>
          <Form.Item>
            <Button
              type="primary"
              htmlType="submit"
              loading={loading}
              block
              style={{
                borderRadius: 12,
                height: 48,
                background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
                border: 'none',
                fontWeight: 500,
                fontSize: 16,
              }}
            >
              登录
            </Button>
          </Form.Item>
        </Form>
        <div style={{ textAlign: 'center', marginTop: 16 }}>
          <Text style={{ color: 'rgba(255,255,255,0.5)', fontSize: 12 }}>
            仅限管理员访问
          </Text>
        </div>
        <div style={{ textAlign: 'center', marginTop: 24, borderTop: '1px solid rgba(255,255,255,0.15)', paddingTop: 16 }}>
          <Text style={{ color: 'rgba(255,255,255,0.5)', fontSize: 12, display: 'block', marginBottom: 10 }}>
            <QrcodeOutlined /> 手机 App 扫码快速填写服务器地址
          </Text>
          <QRCodeSVG
            value={window.location.origin}
            size={112}
            bgColor="#ffffff"
            fgColor="#0f0c29"
            style={{ borderRadius: 8, padding: 6, background: '#fff' }}
          />
          <Text
            style={{
              color: 'rgba(255,255,255,0.45)',
              fontSize: 11,
              display: 'block',
              marginTop: 10,
              wordBreak: 'break-all',
            }}
          >
            {window.location.origin}
            {window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1'
              ? '（请通过局域网 IP 访问后再扫码）'
              : ''}
          </Text>
        </div>
      </Card>
    </div>
  );
};

export default Login;