// webui-mobile/src/pages/Login/index.tsx
/**
 * 管理员登录页（移动端版）
 * - 服务器地址（可选）：填写 Jstart 服务器根地址（如 http://192.168.1.100:8080），
 *   留空使用默认地址（VITE_API_BASE / 相对路径）。地址保存于 localStorage，
 *   APK 分发场景下每个用户可指向自己的 Jstart 实例。
 * - 支持扫码快速填入服务器地址（桌面端登录页二维码）。
 * - WebUI 账号 + 密码，提交后存入 localStorage。
 * - 首次配置服务器地址登录成功后，引导进入连接测试面板做连通性校验。
 */

import React, { useRef, useState } from 'react';
import { Button, Dialog, Form, Input, Toast } from 'antd-mobile';
import { EyeOutline, EyeInvisibleOutline } from 'antd-mobile-icons';
import { useNavigate } from 'react-router-dom';
import { login } from '@shared/services/auth';
import { SERVER_URL_KEY, saveServerUrl } from '@shared/utils/request';
import ScanQrModal from '../../components/ScanQrModal';
import ServerCaModal from '../../components/ServerCaModal';
import { saveToken } from '../../auth/tokenStore';
import { getServerCaPem } from '../../native/serverCa';

const Login: React.FC = () => {
  const navigate = useNavigate();
  const [form] = Form.useForm();
  const [scanVisible, setScanVisible] = useState(false);
  const [caVisible, setCaVisible] = useState(false);
  const [caConfigured, setCaConfigured] = useState(() => Boolean(getServerCaPem()));
  const [showPassword, setShowPassword] = useState(false);
  // 首启引导只在"本次实际配置/变更了服务器地址"时弹出一次，避免每次登录打扰
  const guideShownRef = useRef(false);

  const onFinish = async (values: { server_url?: string; username: string; password?: string }) => {
    const entered = (values.server_url || '').trim();
    // 格式校验：http:// 或 https:// 且含合法主机名（识别 http;// 之类手误，避免请求静默回退到相对路径）
    if (entered) {
      let parsed: URL;
      try {
        parsed = new URL(entered);
      } catch {
        Toast.show('服务器地址格式不正确，需以 http:// 或 https:// 开头');
        return;
      }
      if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || !parsed.hostname) {
        Toast.show('服务器地址需以 http:// 或 https:// 开头');
        return;
      }
    }
    const previous = localStorage.getItem(SERVER_URL_KEY) || '';
    const serverJustChanged = !!entered && previous !== entered;
    const username = values.username.trim();
    if (!username) {
      Toast.show('请输入 WebUI 账号');
      return;
    }
    // 账号校验通过后再保存服务器地址（saveServerUrl 会清除旧 token，校验失败不应破坏当前登录态）
    await saveServerUrl(values.server_url || '');
    try {
      const res = await login(username, values.password);
      await saveToken(res.access_token);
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
      // 网络层失败（无 HTTP 响应）：地址不可达 / 格式回退等，单独提示
      if (!error.response) {
        Toast.show('无法连接服务器，请检查服务器地址与网络');
        return;
      }
      const detail = error.response.data?.detail || '登录失败';
      Toast.show(
        error.response.status === 429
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
      onConfirm: async () => {
        form.setFieldsValue({ server_url: parsed.toString() });
        await saveServerUrl(parsed.toString());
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
          className="login-form"
          form={form}
          layout="vertical"
          onFinish={onFinish}
          style={
            {
              '--border-top': 'none',
              '--border-inner': 'none',
              // 覆盖 antd-mobile List 默认白底（.adm-list / .adm-list-body 均为 var(--adm-color-background)），
              // 登录卡片为玻璃拟态，表单区域需保持透明
              '--adm-color-background': 'transparent',
            } as React.CSSProperties
          }
        >
          <Form.Item
            name="server_url"
            initialValue={localStorage.getItem(SERVER_URL_KEY) || ''}
            style={{ marginBottom: 12 }}
          >
            <Input
              name="server_url"
              autoComplete="url"
              placeholder="Jstart 服务器地址"
              clearable
              style={{
                // 深色半透明凹陷背景：与玻璃卡片区分（移动端 WebView 的 backdrop-filter 支持不稳定，浅白透明会与卡片融为一体）
                background: 'rgba(0, 0, 0, 0.28)',
                border: '1px solid rgba(255,255,255,0.35)',
                borderRadius: 12,
                // antd-mobile Input 文字颜色由 --color 变量控制，内联 color 不生效
                '--color': '#fff',
                '--placeholder-color': 'rgba(255,255,255,0.5)',
                '--font-size': '14px',
              } as React.CSSProperties}
            />
          </Form.Item>
          <Form.Item
            name="username"
            rules={[{ required: true, message: '请输入 WebUI 账号' }]}
            style={{ marginBottom: 12 }}
          >
            <Input
              name="username"
              autoComplete="username"
              type="text"
              placeholder="WebUI 账号"
              clearable
              style={{
                // 深色半透明凹陷背景：与玻璃卡片区分（移动端 WebView 的 backdrop-filter 支持不稳定，浅白透明会与卡片融为一体）
                background: 'rgba(0, 0, 0, 0.28)',
                border: '1px solid rgba(255,255,255,0.35)',
                borderRadius: 12,
                // antd-mobile Input 文字颜色由 --color 变量控制，内联 color 不生效
                '--color': '#fff',
                '--placeholder-color': 'rgba(255,255,255,0.5)',
                '--font-size': '14px',
              } as React.CSSProperties}
            />
          </Form.Item>
          <Form.Item
            name="password"
            rules={[{ required: true, message: '请输入登录密码' }]}
            style={{ marginBottom: 20 }}
          >
            <div style={{ position: 'relative' }}>
              <Input
                name="password"
                autoComplete="current-password"
                type={showPassword ? 'text' : 'password'}
                placeholder="登录密码"
                style={{
                  // 深色半透明凹陷背景：与玻璃卡片区分（移动端 WebView 的 backdrop-filter 支持不稳定，浅白透明会与卡片融为一体）
                  background: 'rgba(0, 0, 0, 0.28)',
                  border: '1px solid rgba(255,255,255,0.35)',
                  borderRadius: 12,
                  // antd-mobile Input 文字颜色由 --color 变量控制，内联 color 不生效
                  '--color': '#fff',
                  '--placeholder-color': 'rgba(255,255,255,0.5)',
                  '--font-size': '14px',
                  // 为输入框内右侧的眼睛图标留出空间（与桌面端 Input.Password 同款交互）
                  paddingRight: 40,
                } as React.CSSProperties}
              />
              <div
                onClick={() => setShowPassword((v) => !v)}
                style={{
                  position: 'absolute',
                  right: 8,
                  top: '50%',
                  transform: 'translateY(-50%)',
                  color: 'rgba(255,255,255,0.6)',
                  padding: 6,
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                }}
              >
                {showPassword ? (
                  <EyeOutline style={{ fontSize: 20 }} />
                ) : (
                  <EyeInvisibleOutline style={{ fontSize: 20 }} />
                )}
              </div>
            </div>
          </Form.Item>
          {/* 外层 12px 内边距与 List 条目对齐，使登录按钮与输入框等宽 */}
          <div style={{ padding: '0 12px' }}>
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
          </div>
        </Form>
        <div style={{ textAlign: 'center', marginTop: 16 }}>
          <Button
            size="mini"
            color="primary"
            fill="outline"
            onClick={() => setScanVisible(true)}
            style={{ '--border-color': 'rgba(255,255,255,0.4)', '--text-color': 'rgba(255,255,255,0.8)' }}
          >
            扫码
          </Button>
          <div style={{ marginTop: 6 }}>
            <Button
              size="mini"
              fill="none"
              onClick={() => setCaVisible(true)}
              style={{ color: caConfigured ? '#b7f5c8' : 'rgba(255,255,255,0.55)' }}
            >
              {caConfigured ? '已配置自定义 CA（点击修改）' : '自签 HTTPS：配置 CA'}
            </Button>
          </div>
          <div style={{ color: 'rgba(255,255,255,0.45)', fontSize: 12, marginTop: 10 }}>
            留空则使用默认地址（VITE_API_BASE / 相对路径）
          </div>
        </div>
        <div style={{ textAlign: 'center', marginTop: 12, color: 'rgba(255,255,255,0.5)', fontSize: 12 }}>
          仅限管理员访问
        </div>
      </div>
      <ScanQrModal
        visible={scanVisible}
        onClose={() => setScanVisible(false)}
        onResult={handleScanResult}
      />
      <ServerCaModal
        visible={caVisible}
        onClose={() => {
          setCaVisible(false);
          setCaConfigured(Boolean(getServerCaPem()));
        }}
      />
    </div>
  );
};

export default Login;
