// webui-frontend/src/pages/ExpressionManage/index.tsx
/**
 * 表情映射管理页面。
 *
 * 功能：
 *  - 三个 Tab 页签分别管理 Emoji、小表情（mface）、大表情（face）的文本标签映射
 *  - 每个映射由（标签 → 表情值）组成，支持增、删、改操作
 *  - FaceImg 组件：带加载失败回退的图片渲染
 *
 * 注意：表情图片 URL 来自后端，有可能加载失败，FaceImg 组件内部监听 onerror 事件处理。
 */

import React, { useEffect, useState, useCallback } from 'react';
import { Card, Table, Button, Modal, Input, Space, App, Tabs, Tag, Form, Typography } from 'antd';
import {
  PlusOutlined,
  DeleteOutlined,
  EditOutlined,
} from '@ant-design/icons';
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
import type { MfaceMapping, FaceValue } from '@shared/services/expression';

/**
 * 表情图片渲染组件（带加载失败回退）。
 *
 * 监听 img.onerror 事件，加载失败时显示"加载失败"文本替代破碎图标。
 * 每次 src 变化时重新绑定事件监听器。
 */
const FaceImg: React.FC<{ src: string }> = ({ src }) => {
  const [failed, setFailed] = React.useState(false);
  const imgRef = React.useRef<HTMLImageElement>(null);
  React.useEffect(() => {
    // src 变化时重置失败态，否则旧失败会永久阻塞新 URL 的加载
    setFailed(false);
    if (!imgRef.current) return;
    const img = imgRef.current;
    const onError = () => setFailed(true);
    img.addEventListener('error', onError);
    return () => img.removeEventListener('error', onError);
  }, [src]);
  if (failed) return <span style={{ fontSize: 11, color: '#bbb' }}>加载失败</span>;
  return <img ref={imgRef} src={src} width={36} height={36} style={{ borderRadius: 4 }} alt="" />;
};

const { Text } = Typography;

const EmojiTab: React.FC = () => {
  const [mappings, setMappings] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [modalVisible, setModalVisible] = useState(false);
  const [editKey, setEditKey] = useState<string>('');
  const [form] = Form.useForm();
  const { message } = App.useApp();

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

  useEffect(() => { fetch(); }, [fetch]);

  const handleAdd = () => {
    setEditKey('');
    form.resetFields();
    setModalVisible(true);
  };

  const handleEdit = (key: string, emoji: string) => {
    setEditKey(key);
    form.setFieldsValue({ key, emoji });
    setModalVisible(true);
  };

  const handleDelete = async (key: string) => {
    try {
      const res = await deleteEmojiMapping(key);
      message.success(res.message);
      await fetch();
    } catch (err: any) {
      message.error(err.response?.data?.detail || '删除失败');
    }
  };

  const handleSave = async () => {
    try {
      const values = await form.validateFields();
      const key = values.key;
      const res = await setEmojiMapping(key, { emoji: values.emoji });
      message.success(res.message);
      setModalVisible(false);
      await fetch();
    } catch (err: any) {
      if (err.response) message.error(err.response?.data?.detail || '保存失败');
    }
  };

  const dataSource = Object.entries(mappings).map(([k, v]) => ({ key: k, emoji: v }));

  const columns = [
    { title: '标签', dataIndex: 'key', width: 120 },
    { title: 'Emoji', dataIndex: 'emoji', render: (v: string) => <span style={{ fontSize: 18 }}>{v}</span>, width: 80 },
    {
      title: '操作', width: 160,
      render: (_: any, record: any) => (
        <Space>
          <Button size="small" icon={<EditOutlined />} onClick={() => handleEdit(record.key, record.emoji)}>编辑</Button>
          <Button size="small" icon={<DeleteOutlined />} danger onClick={() => handleDelete(record.key)}>删除</Button>
        </Space>
      ),
    },
  ];

  return (
    <>
      <Card
        size="small"
        styles={{ body: { padding: 0 } }}
        extra={<Button type="primary" icon={<PlusOutlined />} onClick={handleAdd}>新增映射</Button>}
      >
        <Table
          dataSource={dataSource}
          columns={columns}
          loading={loading}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          scroll={{ y: 'calc(100vh - 320px)' }}
          size="small"
        />
      </Card>
      <Modal
        title={editKey ? `编辑映射: ${editKey}` : '新增映射'}
        open={modalVisible}
        onOk={handleSave}
        onCancel={() => setModalVisible(false)}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="key" label="标签" rules={[{ required: true, message: '请输入标签名' }]}>
            <Input disabled={!!editKey} placeholder="如 开心、点赞" />
          </Form.Item>
          <Form.Item name="emoji" label="Unicode Emoji" rules={[{ required: true, message: '请输入 emoji 字符' }]}>
            <Input placeholder="如 😊" />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
};

const MfaceTab: React.FC = () => {
  const [mappings, setMappings] = useState<Record<string, MfaceMapping>>({});
  const [loading, setLoading] = useState(true);
  const [modalVisible, setModalVisible] = useState(false);
  const [editKey, setEditKey] = useState<string>('');
  const [form] = Form.useForm();
  const { message } = App.useApp();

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

  useEffect(() => { fetch(); }, [fetch]);

  const handleAdd = () => {
    setEditKey('');
    form.resetFields();
    setModalVisible(true);
  };

  const handleEdit = (key: string, mapping: MfaceMapping) => {
    setEditKey(key);
    form.setFieldsValue({ ...mapping, key });
    setModalVisible(true);
  };

  const handleDelete = async (key: string) => {
    try {
      const res = await deleteMfaceMapping(key);
      message.success(res.message);
      await fetch();
    } catch (err: any) {
      message.error(err.response?.data?.detail || '删除失败');
    }
  };

  const handleSave = async () => {
    try {
      const values = await form.validateFields();
      const key = values.key;
      const res = await setMfaceMapping(key, {
        emoji_package_id: values.emoji_package_id,
        emoji_id: values.emoji_id,
        summary: values.summary,
      });
      message.success(res.message);
      setModalVisible(false);
      await fetch();
    } catch (err: any) {
      if (err.response) message.error(err.response?.data?.detail || '保存失败');
    }
  };

  const dataSource = Object.entries(mappings).map(([k, m]) => ({ ...m, key: k }));

  const columns = [
    { title: '标签', dataIndex: 'key', width: 120 },
    { title: '表情包 ID', dataIndex: 'emoji_package_id', width: 100 },
    { title: '表情 ID', dataIndex: 'emoji_id', width: 100 },
    { title: '预览', dataIndex: 'summary', render: (v: string) => <Tag>{v}</Tag>, width: 200 },
    {
      title: '操作', width: 160,
      render: (_: any, record: any) => (
        <Space>
          <Button size="small" icon={<EditOutlined />} onClick={() => handleEdit(record.key, record)}>编辑</Button>
          <Button size="small" icon={<DeleteOutlined />} danger onClick={() => handleDelete(record.key)}>删除</Button>
        </Space>
      ),
    },
  ];

  return (
    <>
      <Card
        size="small"
        styles={{ body: { padding: 0 } }}
        extra={<Button type="primary" icon={<PlusOutlined />} onClick={handleAdd}>新增映射</Button>}
      >
        <Table
          dataSource={dataSource}
          columns={columns}
          loading={loading}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          scroll={{ y: 'calc(100vh - 320px)' }}
          size="small"
        />
      </Card>
      <Modal
        title={editKey ? `编辑映射: ${editKey}` : '新增映射'}
        open={modalVisible}
        onOk={handleSave}
        onCancel={() => setModalVisible(false)}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="key" label="标签" rules={[{ required: true, message: '请输入标签名' }]}>
            <Input disabled={!!editKey} placeholder="如 开心、点赞" />
          </Form.Item>
          <Form.Item name="emoji_package_id" label="表情包 ID" rules={[{ required: true }]}>
            <Input placeholder="如 1" />
          </Form.Item>
          <Form.Item name="emoji_id" label="表情 ID" rules={[{ required: true }]}>
            <Input placeholder="如 108" />
          </Form.Item>
          <Form.Item name="summary" label="预览文本">
            <Input placeholder="如 [开心]" />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
};

const FaceTab: React.FC = () => {
  const [mappings, setMappings] = useState<Record<string, FaceValue>>({});
  const [loading, setLoading] = useState(true);
  const [modalVisible, setModalVisible] = useState(false);
  const [editKey, setEditKey] = useState<string>('');
  const [form] = Form.useForm();
  const { message } = App.useApp();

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

  useEffect(() => { fetch(); }, [fetch]);

  const handleAdd = () => {
    setEditKey('');
    form.resetFields();
    setModalVisible(true);
  };

  const handleEdit = (key: string, value: FaceValue) => {
    setEditKey(key);
    form.setFieldsValue({ key, id: value.id });
    setModalVisible(true);
  };

  const handleDelete = async (key: string) => {
    try {
      const res = await deleteFaceMapping(key);
      message.success(res.message);
      await fetch();
    } catch (err: any) {
      message.error(err.response?.data?.detail || '删除失败');
    }
  };

  const handleSave = async () => {
    try {
      const values = await form.validateFields();
      const key = values.key;
      const res = await setFaceMapping(key, { id: Number(values.id) });
      message.success(res.message);
      setModalVisible(false);
      await fetch();
    } catch (err: any) {
      if (err.response) message.error(err.response?.data?.detail || '保存失败');
    }
  };

  const dataSource = Object.entries(mappings).map(([k, v]) => ({ ...v, key: k }));

  const columns = [
    { title: '标签', dataIndex: 'key', width: 120 },
    { title: 'Face ID', dataIndex: 'id', width: 80 },
    {
      title: '预览', width: 80,
      render: (_: any, record: any) => record.preview_url ? (
        <FaceImg src={record.preview_url} />
      ) : (
        <Tag style={{ fontSize: 11 }}>{`ID: ${record.id}`}</Tag>
      ),
    },
    {
      title: '操作', width: 160,
      render: (_: any, record: any) => (
        <Space>
          <Button size="small" icon={<EditOutlined />} onClick={() => handleEdit(record.key, record)}>编辑</Button>
          <Button size="small" icon={<DeleteOutlined />} danger onClick={() => handleDelete(record.key)}>删除</Button>
        </Space>
      ),
    },
  ];

  return (
    <>
      <Card
        size="small"
        styles={{ body: { padding: 0 } }}
        extra={<Button type="primary" icon={<PlusOutlined />} onClick={handleAdd}>新增映射</Button>}
      >
        <Table
          dataSource={dataSource}
          columns={columns}
          loading={loading}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          scroll={{ y: 'calc(100vh - 320px)' }}
          size="small"
        />
      </Card>
      <Modal
        title={editKey ? `编辑映射: ${editKey}` : '新增映射'}
        open={modalVisible}
        onOk={handleSave}
        onCancel={() => setModalVisible(false)}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="key" label="标签" rules={[{ required: true, message: '请输入标签名' }]}>
            <Input disabled={!!editKey} placeholder="如 开心、点赞" />
          </Form.Item>
          <Form.Item name="id" label="Face ID" rules={[{ required: true, message: '请输入 Face ID' }]}>
            <Input type="number" placeholder="如 0、76" />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
};

const ExpressionManage: React.FC = () => {
  return (
    <div>
      <Card style={{ marginBottom: 16 }} size="small" styles={{ body: { padding: '12px 24px' } }}>
        <Text type="secondary">
          管理 <code>[表情:标签]</code> 语法到 Unicode Emoji / 商城表情（mface）/ QQ 小黄豆（face）的映射。
          所有修改自动持久化到 <code>data/memes/</code> 下对应的 JSON 文件。
        </Text>
      </Card>
      <Tabs
        items={[
          { key: 'emoji', label: 'Unicode Emoji', children: <EmojiTab /> },
          { key: 'mface', label: '商城表情 (mface)', children: <MfaceTab /> },
          { key: 'face', label: 'QQ 小黄豆 (face)', children: <FaceTab /> },
        ]}
      />
    </div>
  );
};

export default ExpressionManage;
