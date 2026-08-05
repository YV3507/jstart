// webui-mobile/src/pages/Login/index.tsx
/**
 * 管理员登录页（移动端版）
 * - 服务器地址（可选）：填写 Jstart 服务器根地址（如 http://192.168.1.100:8080），
 *   留空使用默认地址（VITE_API_BASE / 相对路径）。地址保存于 localStorage，
 *   APK 分发场景下每个用户可指向自己的 Jstart 实例。
 * - QQ 号 + 可选密码，提交后存入 localStorage
 */

import React from 'react';
import { Button, Form, Input, Toast } from 'antd-mobile';
import { useNavigate } from 'react-router-dom';
import { login } from '../../services/auth';
import { SERVER_URL_KEY, saveServerUrl } from '../../utils/request';

const Login: React.FC = () => {
  const navigate = useNavigate();

  const onFinish = async (values: { server_url?: string; user_id: string; password?: string }) => {
    // 先保存服务器地址（变更时自动清除旧 token），再执行登录
    saveServerUrl(values.server_url || '');
    const userId = Number(values.user_id);
    if (isNaN(userId) || !values.user_id) {
      Toast.show('请输入有效的管理员QQ号');
      return;
    }
    try {
      const res = await login(userId, values.password);
      localStorage.setItem('token', res.access_token);
      Toast.show({ icon: 'success', content: '登录成功' });
      navigate('/', { replace: true });
    } catch (error: any) {
      const detail = error.response?.data?.detail || '登录失败';
      Toast.show(
        error.response?.status === 429
          ? '登录尝试过于频繁，请稍后再试'
          : `${detail}。连续失败多次可能被暂时限制`
      );
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        background: 'linear-gradient(135deg, #0f0c29 0%, #302b63 50%, #24243e 100%)',
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
        padding: 24,
      }}
    >
      <div
        style={{
          width: '100%',
          maxWidth: 420,
          background: 'rgba(255,255,255,0.1)',
          backdropFilter: 'blur(12px)',
          border: '1px solid rgba(255,255,255,0.2)',
          borderRadius: 24,
          padding: '28px 24px',
        }}
      >
        <div style={{ textAlign: 'center', marginBottom: 28 }}>
          <div
            style={{
              width: 88,
              height: 88,
              margin: '0 auto',
              borderRadius: 22,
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
          <h2 style={{ marginTop: 14, marginBottom: 0, color: '#fff', fontSize: 22 }}>
            Jia's Bedroom
          </h2>
          <div style={{ color: 'rgba(255,255,255,0.7)', fontSize: 13 }}>
            只有家长能进哦
          </div>
        </div>

        <Form
          layout="vertical"
          onFinish={onFinish}
          style={{ '--border-top': 'none', '--border-inner': 'none' } as React.CSSProperties}
        >
          <Form.Item
            name="server_url"
            initialValue={localStorage.getItem(SERVER_URL_KEY) || ''}
            style={{ marginBottom: 12 }}
          >
            <Input
              placeholder="Jstart 服务器地址（如 http://192.168.1.100:8080）"
              clearable
              style={{
                background: 'rgba(255,255,255,0.1)',
                border: '1px solid rgba(255,255,255,0.2)',
                borderRadius: 12,
                color: '#fff',
                '--placeholder-color': 'rgba(255,255,255,0.5)',
                '--font-size': '16px',
              } as React.CSSProperties}
            />
          </Form.Item>
          <div style={{ color: 'rgba(255,255,255,0.45)', fontSize: 12, marginBottom: 12 }}>
            留空则使用默认地址（VITE_API_BASE / 相对路径）
          </div>
          <Form.Item
            name="user_id"
            rules={[{ required: true, message: '请输入管理员QQ号' }]}
            style={{ marginBottom: 12 }}
          >
            <Input
              type="number"
              placeholder="管理员QQ号"
              clearable
              style={{
                background: 'rgba(255,255,255,0.1)',
                border: '1px solid rgba(255,255,255,0.2)',
                borderRadius: 12,
                color: '#fff',
                '--placeholder-color': 'rgba(255,255,255,0.5)',
                '--font-size': '16px',
              } as React.CSSProperties}
            />
          </Form.Item>
          <Form.Item name="password" style={{ marginBottom: 20 }}>
            <Input
              type="password"
              placeholder="密码（可选）"
              clearable
              style={{
                background: 'rgba(255,255,255,0.1)',
                border: '1px solid rgba(255,255,255,0.2)',
                borderRadius: 12,
                color: '#fff',
                '--placeholder-color': 'rgba(255,255,255,0.5)',
                '--font-size': '16px',
              } as React.CSSProperties}
            />
          </Form.Item>
          <Button
            block
            type="submit"
            color="primary"
            size="large"
            style={{
              borderRadius: 12,
              background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
              border: 'none',
              fontWeight: 500,
            }}
          >
            登录
          </Button>
        </Form>
        <div style={{ textAlign: 'center', marginTop: 16, color: 'rgba(255,255,255,0.5)', fontSize: 12 }}>
          仅限管理员访问
        </div>
      </div>
    </div>
  );
};

export default Login;
