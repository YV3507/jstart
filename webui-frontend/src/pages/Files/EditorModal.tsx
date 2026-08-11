// webui-frontend/src/pages/Files/EditorModal.tsx
/**
 * 文件在线编辑弹窗
 * - 打开时 GET /files/read 读取白名单文本（后端已做编码嗅探/大小限制/二进制检测）
 * - CodeMirror 组件与语言包均动态 import：编辑时才加载，不进主 bundle（服务器内存受限）
 * - 保存 PUT /files/write，后端自动备份 .bak；settings.json 由后端拒绝直写
 */
import React, { useEffect, useRef, useState } from 'react';
import { App, Button, Modal, Space, Spin, Tag } from 'antd';
import type { Extension } from '@codemirror/state';
import request from '@shared/utils/request';

// 与后端 _EDITABLE_EXTENSIONS 保持一致的子集（未映射的语言用 plaintext）
const LANG_LOADERS: Record<string, () => Promise<Extension>> = {
  '.json': () => import('@codemirror/lang-json').then((m) => m.json()),
  '.md': () => import('@codemirror/lang-markdown').then((m) => m.markdown()),
  '.yaml': () => import('@codemirror/lang-yaml').then((m) => m.yaml()),
  '.yml': () => import('@codemirror/lang-yaml').then((m) => m.yaml()),
  '.py': () => import('@codemirror/lang-python').then((m) => m.python()),
};

// 动态加载 CodeMirror 主体（含 basicSetup），避免主包膨胀
const CodeMirror = React.lazy(() => import('@uiw/react-codemirror'));

export interface EditableEntry {
  name: string;
  path: string;
}

interface Props {
  entry: EditableEntry | null;
  onClose: () => void;
  onSaved: () => void;
}

const EditorModal: React.FC<Props> = ({ entry, onClose, onSaved }) => {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [content, setContent] = useState('');
  const [encoding, setEncoding] = useState('utf-8');
  const [saving, setSaving] = useState(false);
  const [extensions, setExtensions] = useState<Extension[]>([]);
  // 打开期间持久化，避免 Modal 关闭动画时请求被取消
  const pathRef = useRef('');

  useEffect(() => {
    if (!entry) return;
    pathRef.current = entry.path;
    setContent('');
    setEncoding('utf-8');
    setExtensions([]);
    setLoading(true);
    const ext = entry.name.toLowerCase();
    const dot = ext.lastIndexOf('.');
    const loader = dot >= 0 ? LANG_LOADERS[ext.slice(dot)] : undefined;
    if (loader) {
      loader()
        .then((lang) => setExtensions([lang]))
        .catch(() => setExtensions([])); // 语言加载失败退化为 plaintext
    }
    request
      .get<{ content: string; encoding: string }>('/files/read', {
        params: { path: entry.path },
      })
      .then((data) => {
        setContent(data.content);
        setEncoding(data.encoding);
      })
      .catch(() => {
        // 全局拦截器已提示错误
      })
      .finally(() => setLoading(false));
  }, [entry]);

  const handleSave = async () => {
    if (!entry) return;
    setSaving(true);
    try {
      await request.put('/files/write', {
        path: entry.path,
        content,
        encoding,
      });
      message.success(`已保存 ${entry.name}`);
      onSaved();
      onClose();
    } catch {
      // 全局拦截器已提示错误
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      title={
        entry ? (
          <Space size={8}>
            编辑 {entry.name}
            <Tag style={{ marginInlineEnd: 0 }}>{encoding.toUpperCase()}</Tag>
          </Space>
        ) : (
          '编辑文件'
        )
      }
      open={!!entry}
      onCancel={onClose}
      width={860}
      destroyOnHidden
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={saving} disabled={loading} onClick={handleSave}>
            保存
          </Button>
        </Space>
      }
    >
      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 48 }}>
          <Spin tip="读取中…" />
        </div>
      ) : (
        <React.Suspense fallback={<Spin style={{ display: 'block', margin: '48px auto' }} />}>
          <CodeMirror
            value={content}
            onChange={setContent}
            extensions={extensions}
            height="60vh"
            style={{ fontSize: 13, textAlign: 'left' }}
          />
        </React.Suspense>
      )}
    </Modal>
  );
};

export default EditorModal;
