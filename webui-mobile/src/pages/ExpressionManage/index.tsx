// webui-mobile/src/pages/ExpressionManage/index.tsx
/**
 * 表情映射管理（移动端版）
 * - 三个 Tab：Unicode Emoji / 商城表情（mface）/ QQ 小黄豆（face）
 * - 每个 Tab 为映射列表，支持新增 / 编辑 / 删除
 */

import React, { useState, useEffect, useCallback } from 'react';
import {
  Tabs,
  List,
  Tag,
  Button,
  Popup,
  Form,
  Input,
  Dialog,
  Toast,
  SpinLoading,
} from 'antd-mobile';
import {
  getEmojiMappings,
  getMfaceMappings,
  getFaceMappings,
  setEmojiMapping,
  setMfaceMapping,
  deleteEmojiMapping,
  deleteMfaceMapping,
  setFaceMapping,
  deleteFaceMapping,
} from '@shared/services/expression';
import type { MfaceMapping } from '@shared/services/expression';

/** 表情图片渲染（带加载失败回退） */
const FaceImg: React.FC<{ src: string }> = ({ src }) => {
  const [failed, setFailed] = useState(false);
  return failed ? (
    <span style={{ fontSize: 11, color: '#bbb' }}>加载失败</span>
  ) : (
    <img
      src={src}
      width={36}
      height={36}
      style={{ borderRadius: 6, objectFit: 'cover' }}
      alt=""
      onError={() => setFailed(true)}
    />
  );
};

// =============================================================================
// Unicode Emoji Tab
// =============================================================================
const EmojiTab: React.FC = () => {
  const [mappings, setMappings] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [popupVisible, setPopupVisible] = useState(false);
  const [editKey, setEditKey] = useState<string>('');
  const [form] = Form.useForm();

  const fetch = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getEmojiMappings();
      setMappings(data.mappings);
    } catch {
      setMappings({});
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetch();
  }, [fetch]);

  const handleAdd = () => {
    setEditKey('');
    form.resetFields();
    setPopupVisible(true);
  };

  const handleEdit = (key: string, emoji: string) => {
    setEditKey(key);
    form.setFieldsValue({ key, emoji });
    setPopupVisible(true);
  };

  const handleDelete = (key: string) => {
    Dialog.confirm({
      content: `确定删除映射「${key}」吗？`,
      confirmText: '删除',
      onConfirm: async () => {
        try {
          const res = await deleteEmojiMapping(key);
          Toast.show({ icon: 'success', content: res.message });
          await fetch();
        } catch (err: any) {
          Toast.show({ icon: 'fail', content: err.response?.data?.detail || '删除失败' });
        }
      },
    });
  };

  const handleSave = async (values: { key: string; emoji: string }) => {
    try {
      const res = await setEmojiMapping(values.key, { emoji: values.emoji });
      Toast.show({ icon: 'success', content: res.message });
      setPopupVisible(false);
      await fetch();
    } catch (err: any) {
      Toast.show({ icon: 'fail', content: err.response?.data?.detail || '保存失败' });
    }
  };

  const entries = Object.entries(mappings);

  return (
    <div style={{ padding: 12 }}>
      <Button color="primary" size="small" style={{ marginBottom: 12 }} onClick={handleAdd}>
        + 新增映射
      </Button>
      {loading ? (
        <div style={{ textAlign: 'center', padding: 40 }}>
          <SpinLoading />
        </div>
      ) : entries.length === 0 ? (
        <div style={{ textAlign: 'center', color: '#999', padding: 40 }}>暂无映射</div>
      ) : (
        <List style={{ '--border-top': 'none' } as React.CSSProperties}>
          {entries.map(([k, v]) => (
            <List.Item
              key={k}
              prefix={<span style={{ fontSize: 24 }}>{v}</span>}
              description={<span className="break-all">{k}</span>}
              extra={
                <div style={{ display: 'flex', gap: 12 }}>
                  <span style={{ color: '#667eea', fontSize: 13 }} onClick={() => handleEdit(k, v)}>
                    编辑
                  </span>
                  <span style={{ color: '#ff3141', fontSize: 13 }} onClick={() => handleDelete(k)}>
                    删除
                  </span>
                </div>
              }
            >
              Emoji 映射
            </List.Item>
          ))}
        </List>
      )}

      <Popup
        visible={popupVisible}
        onMaskClick={() => setPopupVisible(false)}
        bodyStyle={{ borderTopLeftRadius: 16, borderTopRightRadius: 16 }}
      >
        <div style={{ padding: 16 }}>
          <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>
            {editKey ? `编辑映射: ${editKey}` : '新增映射'}
          </div>
          <Form form={form} layout="vertical" onFinish={handleSave}>
            <Form.Item name="key" label="标签" rules={[{ required: true, message: '请输入标签名' }]}>
              <Input placeholder="如 开心、点赞" disabled={!!editKey} clearable />
            </Form.Item>
            <Form.Item name="emoji" label="Unicode Emoji" rules={[{ required: true, message: '请输入 emoji 字符' }]}>
              <Input placeholder="如 😊" clearable />
            </Form.Item>
            <Button block color="primary" size="large" type="submit">
              保存
            </Button>
          </Form>
        </div>
      </Popup>
    </div>
  );
};

// =============================================================================
// 商城表情（mface）Tab
// =============================================================================
const MfaceTab: React.FC = () => {
  const [mappings, setMappings] = useState<Record<string, MfaceMapping>>({});
  const [loading, setLoading] = useState(true);
  const [popupVisible, setPopupVisible] = useState(false);
  const [editKey, setEditKey] = useState<string>('');
  const [form] = Form.useForm();

  const fetch = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getMfaceMappings();
      setMappings(data.mappings);
    } catch {
      setMappings({});
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetch();
  }, [fetch]);

  const handleAdd = () => {
    setEditKey('');
    form.resetFields();
    setPopupVisible(true);
  };

  const handleEdit = (key: string, mapping: MfaceMapping) => {
    setEditKey(key);
    form.setFieldsValue({ ...mapping, key });
    setPopupVisible(true);
  };

  const handleDelete = (key: string) => {
    Dialog.confirm({
      content: `确定删除映射「${key}」吗？`,
      confirmText: '删除',
      onConfirm: async () => {
        try {
          const res = await deleteMfaceMapping(key);
          Toast.show({ icon: 'success', content: res.message });
          await fetch();
        } catch (err: any) {
          Toast.show({ icon: 'fail', content: err.response?.data?.detail || '删除失败' });
        }
      },
    });
  };

  const handleSave = async (values: any) => {
    try {
      const res = await setMfaceMapping(values.key, {
        emoji_package_id: values.emoji_package_id,
        emoji_id: values.emoji_id,
        summary: values.summary,
      });
      Toast.show({ icon: 'success', content: res.message });
      setPopupVisible(false);
      await fetch();
    } catch (err: any) {
      Toast.show({ icon: 'fail', content: err.response?.data?.detail || '保存失败' });
    }
  };

  const entries = Object.entries(mappings);

  return (
    <div style={{ padding: 12 }}>
      <Button color="primary" size="small" style={{ marginBottom: 12 }} onClick={handleAdd}>
        + 新增映射
      </Button>
      {loading ? (
        <div style={{ textAlign: 'center', padding: 40 }}>
          <SpinLoading />
        </div>
      ) : entries.length === 0 ? (
        <div style={{ textAlign: 'center', color: '#999', padding: 40 }}>暂无映射</div>
      ) : (
        <List style={{ '--border-top': 'none' } as React.CSSProperties}>
          {entries.map(([k, m]) => (
            <List.Item
              key={k}
              description={
                <span style={{ fontSize: 12, color: '#999' }}>
                  表情包 {m.emoji_package_id} · 表情 {m.emoji_id}
                  {m.summary ? ` · ${m.summary}` : ''}
                </span>
              }
              extra={
                <div style={{ display: 'flex', gap: 12 }}>
                  <span style={{ color: '#667eea', fontSize: 13 }} onClick={() => handleEdit(k, m)}>
                    编辑
                  </span>
                  <span style={{ color: '#ff3141', fontSize: 13 }} onClick={() => handleDelete(k)}>
                    删除
                  </span>
                </div>
              }
            >
              <div className="break-all">{k}</div>
            </List.Item>
          ))}
        </List>
      )}

      <Popup
        visible={popupVisible}
        onMaskClick={() => setPopupVisible(false)}
        bodyStyle={{ borderTopLeftRadius: 16, borderTopRightRadius: 16 }}
      >
        <div style={{ padding: 16 }}>
          <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>
            {editKey ? `编辑映射: ${editKey}` : '新增映射'}
          </div>
          <Form form={form} layout="vertical" onFinish={handleSave}>
            <Form.Item name="key" label="标签" rules={[{ required: true, message: '请输入标签名' }]}>
              <Input placeholder="如 开心、点赞" disabled={!!editKey} clearable />
            </Form.Item>
            <Form.Item name="emoji_package_id" label="表情包 ID" rules={[{ required: true }]}>
              <Input placeholder="如 1" clearable />
            </Form.Item>
            <Form.Item name="emoji_id" label="表情 ID" rules={[{ required: true }]}>
              <Input placeholder="如 108" clearable />
            </Form.Item>
            <Form.Item name="summary" label="预览文本">
              <Input placeholder="如 [开心]" clearable />
            </Form.Item>
            <Button block color="primary" size="large" type="submit">
              保存
            </Button>
          </Form>
        </div>
      </Popup>
    </div>
  );
};

// =============================================================================
// QQ 小黄豆（face）Tab
// =============================================================================
const FaceTab: React.FC = () => {
  const [mappings, setMappings] = useState<Record<string, { id: number; preview_url: string }>>({});
  const [loading, setLoading] = useState(true);
  const [popupVisible, setPopupVisible] = useState(false);
  const [editKey, setEditKey] = useState<string>('');
  const [form] = Form.useForm();

  const fetch = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getFaceMappings();
      setMappings(data.mappings);
    } catch {
      setMappings({});
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetch();
  }, [fetch]);

  const handleAdd = () => {
    setEditKey('');
    form.resetFields();
    setPopupVisible(true);
  };

  const handleEdit = (key: string, value: { id: number }) => {
    setEditKey(key);
    form.setFieldsValue({ key, id: value.id });
    setPopupVisible(true);
  };

  const handleDelete = (key: string) => {
    Dialog.confirm({
      content: `确定删除映射「${key}」吗？`,
      confirmText: '删除',
      onConfirm: async () => {
        try {
          const res = await deleteFaceMapping(key);
          Toast.show({ icon: 'success', content: res.message });
          await fetch();
        } catch (err: any) {
          Toast.show({ icon: 'fail', content: err.response?.data?.detail || '删除失败' });
        }
      },
    });
  };

  const handleSave = async (values: { key: string; id: string }) => {
    try {
      const res = await setFaceMapping(values.key, { id: Number(values.id) });
      Toast.show({ icon: 'success', content: res.message });
      setPopupVisible(false);
      await fetch();
    } catch (err: any) {
      Toast.show({ icon: 'fail', content: err.response?.data?.detail || '保存失败' });
    }
  };

  const entries = Object.entries(mappings);

  return (
    <div style={{ padding: 12 }}>
      <Button color="primary" size="small" style={{ marginBottom: 12 }} onClick={handleAdd}>
        + 新增映射
      </Button>
      {loading ? (
        <div style={{ textAlign: 'center', padding: 40 }}>
          <SpinLoading />
        </div>
      ) : entries.length === 0 ? (
        <div style={{ textAlign: 'center', color: '#999', padding: 40 }}>暂无映射</div>
      ) : (
        <List style={{ '--border-top': 'none' } as React.CSSProperties}>
          {entries.map(([k, v]) => (
            <List.Item
              key={k}
              prefix={v.preview_url ? <FaceImg src={v.preview_url} /> : <Tag>ID: {v.id}</Tag>}
              description={<span className="break-all">{k}</span>}
              extra={
                <div style={{ display: 'flex', gap: 12 }}>
                  <span style={{ color: '#667eea', fontSize: 13 }} onClick={() => handleEdit(k, v)}>
                    编辑
                  </span>
                  <span style={{ color: '#ff3141', fontSize: 13 }} onClick={() => handleDelete(k)}>
                    删除
                  </span>
                </div>
              }
            >
              Face ID: {v.id}
            </List.Item>
          ))}
        </List>
      )}

      <Popup
        visible={popupVisible}
        onMaskClick={() => setPopupVisible(false)}
        bodyStyle={{ borderTopLeftRadius: 16, borderTopRightRadius: 16 }}
      >
        <div style={{ padding: 16 }}>
          <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>
            {editKey ? `编辑映射: ${editKey}` : '新增映射'}
          </div>
          <Form form={form} layout="vertical" onFinish={handleSave}>
            <Form.Item name="key" label="标签" rules={[{ required: true, message: '请输入标签名' }]}>
              <Input placeholder="如 开心、点赞" disabled={!!editKey} clearable />
            </Form.Item>
            <Form.Item name="id" label="Face ID" rules={[{ required: true, message: '请输入 Face ID' }]}>
              <Input type="number" placeholder="如 0、76" clearable />
            </Form.Item>
            <Button block color="primary" size="large" type="submit">
              保存
            </Button>
          </Form>
        </div>
      </Popup>
    </div>
  );
};

// =============================================================================
// ExpressionManage — 主页面
// =============================================================================
const ExpressionManage: React.FC = () => {
  return (
    <div>
      <div style={{ padding: '8px 12px', fontSize: 12, color: '#999', background: '#fff', borderBottom: '1px solid #f0f0f0' }}>
        管理 <code>[表情:标签]</code> 到 Unicode Emoji / 商城表情（mface）/ QQ 小黄豆（face）的映射
      </div>
      <Tabs defaultActiveKey="emoji">
        <Tabs.Tab title="Unicode Emoji" key="emoji">
          <EmojiTab />
        </Tabs.Tab>
        <Tabs.Tab title="商城表情 (mface)" key="mface">
          <MfaceTab />
        </Tabs.Tab>
        <Tabs.Tab title="QQ 小黄豆 (face)" key="face">
          <FaceTab />
        </Tabs.Tab>
      </Tabs>
    </div>
  );
};

export default ExpressionManage;
