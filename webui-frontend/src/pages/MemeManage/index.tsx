// webui-frontend/src/pages/MemeManage/index.tsx
/**
 * 表情包管理页面。
 *
 * 功能：
 *  - 表情包列表：分页展示，支持按标签筛选
 *  - 上传新表情包：beforeUpload 拦截，FormData 上传
 *  - 编辑/删除：弹窗修改标签，Popconfirm 确认删除
 *  - 图片预览：点击图片行查看大图（blob URL 避免缓存问题）
 *  - 自适应滚动高度：使用 useTableHeight Hook
 *
 * 注意：上传逻辑使用 beforeUpload 拦截，不依赖 Upload 组件的自动上传行为。
 */

import React, { useState, useEffect } from 'react';
import {
  Table,
  Button,
  Modal,
  Form,
  Input,
  Upload,
  Tag,
  Popconfirm,
  Spin,
  Space,
  Select,
  Pagination,
  App,
} from 'antd';
import { PlusOutlined, EditOutlined, DeleteOutlined, EyeOutlined } from '@ant-design/icons';
import type { UploadFile } from 'antd/es/upload/interface';
import {
  getMemeList,
  uploadMeme,
  updateMemeTags,
  deleteMeme,
  getMemeImage,
} from '@shared/services/meme';
import type { MemeItem } from '@shared/types';
import { useTableHeight } from '../../hooks/useTableHeight';

const { Option } = Select;

const MemeManage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<MemeItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [tagFilter, setTagFilter] = useState<string>();
  const [modalVisible, setModalVisible] = useState(false);
  const [editModalVisible, setEditModalVisible] = useState(false);
  const [previewVisible, setPreviewVisible] = useState(false);
  const [previewImageUrl, setPreviewImageUrl] = useState('');
  const [previewLoading, setPreviewLoading] = useState(false);
  const [currentMeme, setCurrentMeme] = useState<MemeItem | null>(null);
  const [form] = Form.useForm();
  const [editForm] = Form.useForm();
  const [fileList, setFileList] = useState<UploadFile[]>([]);

  const { tableWrapperRef, scrollY } = useTableHeight({ loading, deps: [data] });
  const { message } = App.useApp();

  const fetchSeqRef = React.useRef(0);

  const fetchData = async () => {
    const seq = ++fetchSeqRef.current;
    setLoading(true);
    try {
      const res = await getMemeList({ page, page_size: pageSize, tag: tagFilter });
      // 仅最新请求应用结果，避免筛选/翻页时旧响应覆盖新数据
      if (seq !== fetchSeqRef.current) return;
      setData(res.items);
      setTotal(res.total);
    } catch (error) {
      if (seq !== fetchSeqRef.current) return;
      message.error('加载失败');
    } finally {
      if (seq === fetchSeqRef.current) setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, [page, pageSize, tagFilter]);

  const previewSeqRef = React.useRef(0);

  // 卸载时回收预览 blob URL，避免泄漏
  useEffect(() => {
    const url = previewImageUrl;
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [previewImageUrl]);

  const handlePreview = async (filePath: string) => {
    const seq = ++previewSeqRef.current;
    setPreviewVisible(true);
    setPreviewLoading(true);
    try {
      const blob = await getMemeImage(filePath);
      // 丢弃过期预览请求（快速连点时旧请求不覆盖新图）
      if (seq !== previewSeqRef.current) return;
      const url = URL.createObjectURL(blob);
      setPreviewImageUrl((prev) => {
        if (prev && prev !== url) URL.revokeObjectURL(prev);
        return url;
      });
    } catch (error) {
      if (seq !== previewSeqRef.current) return;
      message.error('加载图片失败');
    } finally {
      if (seq === previewSeqRef.current) setPreviewLoading(false);
    }
  };

  const closePreview = () => {
    if (previewImageUrl) URL.revokeObjectURL(previewImageUrl);
    setPreviewVisible(false);
    setPreviewImageUrl('');
  };

  const handleAdd = async (values: { tags: string }) => {
    if (fileList.length === 0) {
      message.error('请上传图片');
      return;
    }
    const formData = new FormData();
    formData.append('file', fileList[0].originFileObj!);
    formData.append('tags', values.tags || '');
    try {
      await uploadMeme(formData);
      message.success('添加成功');
      setModalVisible(false);
      form.resetFields();
      setFileList([]);
      fetchData();
    } catch (error) {
      message.error('添加失败');
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await deleteMeme(id);
      message.success('删除成功');
      // 删除末页最后一条后回退页码，避免停留在超出范围的分页上
      if (data.length === 1 && page > 1) {
        setPage(page - 1);
      } else {
        fetchData();
      }
    } catch (error) {
      message.error('删除失败');
    }
  };

  const handleEditTags = async (values: { tags: string }) => {
    if (!currentMeme) return;
    const tags = values.tags.split(',').map((t) => t.trim()).filter(Boolean);
    try {
      await updateMemeTags(currentMeme.id, tags);
      message.success('标签更新成功');
      setEditModalVisible(false);
      fetchData();
    } catch (error) {
      message.error('更新失败');
    }
  };

  // 上传文件变更处理（仅保留最后一个文件，并做校验）
  const handleUploadChange = (info: { fileList: UploadFile[] }) => {
    let newFileList = [...info.fileList];
    // 仅保留最后一个文件
    newFileList = newFileList.slice(-1);
    setFileList(newFileList);
  };

  // 文件上传前校验
  const beforeUpload = (file: File) => {
    const isImage = file.type.startsWith('image/');
    if (!isImage) {
      message.error('只能上传图片文件');
      return Upload.LIST_IGNORE;
    }
    const isLt5M = file.size / 1024 / 1024 < 5;
    if (!isLt5M) {
      message.error('图片大小不能超过5MB');
      return Upload.LIST_IGNORE;
    }
    // 阻止自动上传，由我们手动提交
    return false;
  };

  const columns = [
    { title: 'ID', dataIndex: 'id', width: 80, align: 'center' as const },
    {
      title: '预览',
      dataIndex: 'file_path',
      width: 80,
      align: 'center' as const,
      render: (_: unknown, record: MemeItem) => (
        <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center' }}>
          <Button type="link" icon={<EyeOutlined />} onClick={() => handlePreview(record.file_path)}>
            查看
          </Button>
        </div>
      ),
    },
    {
      title: '标签',
      dataIndex: 'tags',
      align: 'left' as const,
      render: (tags: string[]) => tags.map((tag) => <Tag key={tag} color="blue">{tag}</Tag>),
    },
    {
      title: '使用次数',
      dataIndex: 'usage_count',
      width: 100,
      align: 'center' as const,
      render: (text: number | undefined) => text !== undefined ? text : '0',
    },
    {
      title: '操作',
      width: 200,
      align: 'center' as const,
      render: (_: unknown, record: MemeItem) => (
        <Space>
          <a onClick={() => {
            setCurrentMeme(record);
            editForm.setFieldsValue({ tags: record.tags.join(',') });
            setEditModalVisible(true);
          }}>
            <EditOutlined /> 修改标签
          </a>
          <Popconfirm title="确定删除？" onConfirm={() => handleDelete(record.id)}>
            <a style={{ color: 'red' }}><DeleteOutlined /> 删除</a>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      {/* 顶部操作栏 + 分页控件 */}
      <div
        style={{
          marginBottom: 16,
          flexShrink: 0,
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
        }}
      >
        <Space>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setModalVisible(true)}>
            新增表情包
          </Button>
          <Input.Search
            placeholder="输入标签筛选"
            style={{ width: 200 }}
            onSearch={(value) => setTagFilter(value || undefined)}
            allowClear
          />
        </Space>

        <Space>
          <span style={{ color: '#666' }}>每页</span>
          <Select
            value={pageSize}
            onChange={(value) => {
              setPageSize(value);
              setPage(1);
            }}
            style={{ width: 80 }}
          >
            <Option value={10}>10</Option>
            <Option value={20}>20</Option>
            <Option value={50}>50</Option>
            <Option value={100}>100</Option>
          </Select>
          <span style={{ color: '#666' }}>条</span>

          <Pagination
            current={page}
            pageSize={pageSize}
            total={total}
            showTotal={(total) => `共 ${total} 条`}
            showSizeChanger={false}
            size="small"
            onChange={(p) => setPage(p)}
            style={{ marginLeft: 16 }}
          />
        </Space>
      </div>

      {/* 表格区域 */}
      <div ref={tableWrapperRef} style={{ flex: 1, minHeight: 0 }}>
        <Table
          loading={loading}
          dataSource={data}
          columns={columns}
          rowKey="id"
          scroll={{ y: scrollY }}
          pagination={false}
        />
      </div>

      {/* 新增弹窗 */}
      <Modal
        title="新增表情包"
        open={modalVisible}
        onCancel={() => {
          setModalVisible(false);
          form.resetFields();
          setFileList([]);
        }}
        footer={null}
      >
        <Form form={form} onFinish={handleAdd} layout="vertical">
          <Form.Item name="file" label="图片" rules={[{ required: true }]}>
            <Upload
              fileList={fileList}
              onChange={handleUploadChange}
              beforeUpload={beforeUpload}
              listType="picture-card"
              maxCount={1}
              onRemove={() => setFileList([])}
            >
              {fileList.length === 0 && (
                <div>
                  <PlusOutlined />
                  <div>上传</div>
                </div>
              )}
            </Upload>
          </Form.Item>
          <Form.Item name="tags" label="标签" tooltip="多个标签用英文逗号分隔">
            <Input placeholder="例如：开心,猫,表情包" />
          </Form.Item>
          <Form.Item>
            <Button type="primary" htmlType="submit">提交</Button>
          </Form.Item>
        </Form>
      </Modal>

      {/* 修改标签弹窗 */}
      <Modal
        title="修改标签"
        open={editModalVisible}
        onCancel={() => setEditModalVisible(false)}
        footer={null}
      >
        <Form form={editForm} onFinish={handleEditTags} layout="vertical">
          <Form.Item name="tags" label="标签" rules={[{ required: true }]}>
            <Input placeholder="多个标签用英文逗号分隔" />
          </Form.Item>
          <Form.Item>
            <Button type="primary" htmlType="submit">保存</Button>
          </Form.Item>
        </Form>
      </Modal>

      {/* 图片预览 */}
      <Modal
        open={previewVisible}
        footer={null}
        onCancel={closePreview}
        width="auto"
        centered
        title="图片预览"
      >
        <div style={{ textAlign: 'center', minHeight: 200 }}>
          {previewLoading ? (
            <Spin />
          ) : previewImageUrl ? (
            <img src={previewImageUrl} alt="预览" style={{ maxWidth: '100%', maxHeight: '80vh' }} />
          ) : null}
        </div>
      </Modal>
    </div>
  );
};

export default MemeManage;