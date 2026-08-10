// webui-mobile/src/pages/Login/index.tsx
/**
 * 管理员登录页（移动端版）
 * - 服务器地址（可选）：填写 Jstart 服务器根地址（如 http://192.168.1.100:8080），
 *   留空使用默认地址（VITE_API_BASE / 相对路径）。地址保存于 localStorage，
 *   APK 分发场景下每个用户可指向自己的 Jstart 实例。
 * - 支持扫码快速填入服务器地址（桌面端登录页二维码）。
 * - QQ 号 + 可选密码，提交后存入 localStorage。
 * - 首次配置服务器地址登录成功后，引导进入连接测试面板做连通性校验。
 */

import React, { useRef, useState } from 'react';
import { Button, Dialog, Form, Input, Toast } from 'antd-mobile';
import { useNavigate } from 'react-router-dom';
import { login } from '@shared/services/auth';
import { SERVER_URL_KEY, saveServerUrl } from '@shared/utils/request';
import ScanQrModal from '../../components/ScanQrModal';

const Login: React.FC = () => {
  const navigate = useNavigate();
  const [form] = Form.useForm();
  const [scanVisible, setScanVisible] = useState(false);
  // 首启引导只在"本次实际配置/变更了服务器地址"时弹出一次，避免每次登录打扰
  const guideShownRef = useRef(false);

  const onFinish = async (values: { server_url?: string; user_id: string; password?: string }) => {
    const entered = (values.server_url || '').trim();
    const previous = localStorage.getItem(SERVER_URL_KEY) || '';
    const serverJustChanged = !!entered && previous !== entered;
    const userId = Number(values.user_id);
    if (isNaN(userId) || !values.user_id) {
      Toast.show('请输入有效的管理员QQ号');
      return;
    }
    // QQ 号校验通过后再保存服务器地址（saveServerUrl 会清除旧 token，校验失败不应破坏当前登录态）
    saveServerUrl(values.server_url || '');
    try {
      const res = await login(userId, values.password);
      localStorage.setItem('token', res.access_token);
      Toast.show({ icon: 'success', content: '登录成功' });
      if (serverJustChanged && !guideShownRef.current) {
        guideShownRef.current = true;
        Dialog.confirm({
          title: '连接测试',
          content: '服务器地址已配置，建议进行连通性测试以确认各服务可用。',
          confirmText: '去测试',
          cancelText: '跳过',
          onConfirm: () => navigate('/test', { replace: true }),
          onCancel: () => navigate('/', { replace: true }),
        });
      } else {
        navigate('/', { replace: true });
      }
    } catch (error: any) {
      const detail = error.response?.data?.detail || '登录失败';
      Toast.show(
        error.response?.status === 429
          ? '登录尝试过于频繁，请稍后再试'
          : `${detail}。连续失败多次可能被暂时限制`
      );
    }
  };

  const handleScanResult = (text: string) => {
    setScanVisible(false);
    const url = text.trim();
    if (!url) return;

    // 安全校验：仅接受 http/https 且带合法主机名的地址，防钓鱼二维码注入任意服务器
    let parsed: URL;
    try {
      parsed = new URL(url);
    } catch {
      Toast.show('二维码内容不是有效的服务器地址');
      return;
    }
    if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || !parsed.hostname) {
      Toast.show('二维码内容不是有效的服务器地址');
      return;
    }

    // 确认弹窗：展示解析出的目标地址，避免扫码后误连恶意服务器
    Dialog.confirm({
      title: '确认连接',
      content: `将连接服务器 ${parsed.protocol}//${parsed.host}，确认继续吗？`,
      confirmText: '连接',
      cancelText: '取消',
      onConfirm: () => {
        form.setFieldsValue({ server_url: parsed.toString() });
        saveServerUrl(parsed.toString());
        Toast.show({ icon: 'success', content: '已填入服务器地址' });
      },
    });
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
          form={form}
          layout="vertical"
          onFinish={onFinish}
          style={{ '--border-top': 'none', '--border-inner': 'none' } as React.CSSProperties}
        >
          <Form.Item
            name="server_url"
            initialValue={localStorage.getItem(SERVER_URL_KEY) || ''}
            style={{ marginBottom: 8 }}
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
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              color: 'rgba(255,255,255,0.45)',
              fontSize: 12,
              marginBottom: 12,
            }}
          >
            <span>留空则使用默认地址（VITE_API_BASE / 相对路径）</span>
            <Button
              size="mini"
              color="primary"
              fill="outline"
              onClick={() => setScanVisible(true)}
              style={{ '--border-color': 'rgba(255,255,255,0.4)', '--text-color': 'rgba(255,255,255,0.8)', flexShrink: 0, marginLeft: 8 }}
            >
              扫码
            </Button>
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
      <ScanQrModal
        visible={scanVisible}
        onClose={() => setScanVisible(false)}
        onResult={handleScanResult}
      />
    </div>
  );
};

export default Login;
