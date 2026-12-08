// webui-mobile/src/components/ServerCaModal.tsx
/**
 * 自签 HTTPS 的 CA 证书配置弹窗。
 * 仅在本机 localStorage 保存 PEM，不上传服务器；保存后下一次请求即生效。
 */

import React, { useEffect, useState } from 'react';
import { Button, Popup, TextArea, Toast } from 'antd-mobile';
import {
  clearServerCaPem,
  getServerCaPem,
  isValidCaPem,
  setServerCaPem,
} from '../native/serverCa';

interface Props {
  visible: boolean;
  onClose: () => void;
}

const ServerCaModal: React.FC<Props> = ({ visible, onClose }) => {
  const [value, setValue] = useState('');

  useEffect(() => {
    if (visible) setValue(getServerCaPem() || '');
  }, [visible]);

  const handleSave = () => {
    const pem = value.trim();
    if (!pem) {
      clearServerCaPem();
      Toast.show({ icon: 'success', content: '已清除自定义 CA' });
      onClose();
      return;
    }
    if (!isValidCaPem(pem)) {
      Toast.show('PEM 格式不正确，请粘贴完整证书');
      return;
    }
    setServerCaPem(pem);
    Toast.show({ icon: 'success', content: 'CA 已保存，后续请求生效' });
    onClose();
  };

  const handleClear = () => {
    clearServerCaPem();
    setValue('');
    Toast.show({ icon: 'success', content: '已清除自定义 CA' });
    onClose();
  };

  return (
    <Popup
      visible={visible}
      onMaskClick={onClose}
      position="bottom"
      bodyStyle={{ padding: 16, maxHeight: '85vh', overflowY: 'auto' }}
      destroyOnClose
    >
      <div style={{ fontWeight: 600, fontSize: 16, marginBottom: 6 }}>
        服务器 CA 证书
      </div>
      <div style={{ color: '#999', fontSize: 12, lineHeight: 1.6, marginBottom: 10 }}>
        仅用于自签 HTTPS（例如内网 <code>https://192.168.x.x</code>）。
        粘贴 PEM 格式证书后保存在本机，不会上传到服务器；留空保存即恢复系统信任链。
      </div>
      <TextArea
        value={value}
        onChange={(next) => setValue(next)}
        rows={7}
        placeholder={'-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----'}
        style={{ fontFamily: 'monospace', fontSize: 12 }}
      />
      <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
        <Button block onClick={handleClear}>
          清除
        </Button>
        <Button block color="primary" onClick={handleSave}>
          保存
        </Button>
      </div>
      <div style={{ textAlign: 'center', marginTop: 10 }}>
        <Button size="mini" fill="none" onClick={onClose} style={{ color: '#999' }}>
          取消
        </Button>
      </div>
    </Popup>
  );
};

export default ServerCaModal;
