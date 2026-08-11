// webui-frontend/src/pages/Files/index.tsx
/**
 * 文件管理 / 配置备份页
 * - 顶部：配置导出（下载 settings.json）/ 配置导入（上传 JSON 并应用）
 * - 下方：项目根目录文件浏览器（面包屑导航 + 上传/下载/删除）
 * - 所有路径校验在后端完成（防目录穿越），前端仅做 UI 交互
 */
import React, { useCallback, useEffect, useState } from 'react';
import {
  Breadcrumb,
  Button,
  Card,
  Popconfirm,
  Space,
  Table,
  Typography,
  Upload,
  App,
} from 'antd';
import {
  DownloadOutlined,
  DeleteOutlined,
  EditOutlined,
  FolderOutlined,
  FileOutlined,
  UploadOutlined,
  ReloadOutlined,
  CloudDownloadOutlined,
  CloudUploadOutlined,
} from '@ant-design/icons';
import request from '@shared/utils/request';
import EditorModal, { type EditableEntry } from './EditorModal';

const { Text, Paragraph } = Typography;

interface FileEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size: number;
  mtime: string;
}

// 与后端 files.py _EDITABLE_EXTENSIONS 保持一致的前端白名单（仅控制按钮显隐，
// 最终校验仍在后端，防止通过修改前端绕过限制）。
// 注意：.log 与 .jsonl 刻意不在其中（运行日志 / raw_logs 机器数据，禁止在线编辑）
const EDITABLE_EXTS = new Set([
  '.json', '.yaml', '.yml', '.txt', '.md', '.ini', '.conf',
  '.py', '.toml', '.csv', '.xml', '.html', '.css',
  '.js', '.ts', '.tsx', '.sql', '.sh', '.bat',
]);
const MAX_EDIT_SIZE = 256 * 1024;

function isEditable(entry: FileEntry): boolean {
  if (entry.is_dir || entry.size > MAX_EDIT_SIZE) return false;
  const name = entry.name.toLowerCase();
  const dot = name.lastIndexOf('.');
  return name === '.env' || (dot >= 0 && EDITABLE_EXTS.has(name.slice(dot)));
}

function formatSize(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 * 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`;
  return `${(size / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

// 触发浏览器下载 Blob
function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

const Files: React.FC = () => {
  const { message } = App.useApp();
  const [currentPath, setCurrentPath] = useState('');
  const [items, setItems] = useState<FileEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [editingEntry, setEditingEntry] = useState<EditableEntry | null>(null);

  const load = useCallback(
    async (path: string) => {
      setLoading(true);
      try {
        const data = await request.get<{ items: FileEntry[] }>('/files/list', {
          params: { path },
        });
        setItems(data.items || []);
        setCurrentPath(path);
      } catch {
        // 全局拦截器已提示错误
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    load('');
  }, [load]);

  const handleDownload = async (entry: FileEntry) => {
    try {
      const blob = await request.get<Blob>('/files/download', {
        params: { path: entry.path },
        responseType: 'blob',
      });
      triggerBlobDownload(blob, entry.name);
    } catch {
      // 全局拦截器已提示错误
    }
  };

  const handleDelete = async (entry: FileEntry) => {
    try {
      await request.delete('/files/delete', { params: { path: entry.path } });
      message.success(`已删除 ${entry.name}`);
      load(currentPath);
    } catch {
      // 全局拦截器已提示错误
    }
  };

  const handleUpload = async (file: File) => {
    const form = new FormData();
    form.append('path', currentPath);
    form.append('file', file);
    setUploading(true);
    try {
      await request.post('/files/upload', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      message.success(`已上传 ${file.name}`);
      load(currentPath);
    } catch {
      // 全局拦截器已提示错误
    } finally {
      setUploading(false);
    }
    return false; // 阻止 Upload 默认上传行为
  };

  // ── 配置备份 ──────────────────────────────────────────────
  const handleExportConfig = async () => {
    try {
      const data = await request.get<Record<string, unknown>>('/files/config/export');
      const blob = new Blob([JSON.stringify(data, null, 2)], {
        type: 'application/json;charset=utf-8',
      });
      const ts = new Date().toISOString().slice(0, 10);
      triggerBlobDownload(blob, `jstart-settings-${ts}.json`);
      message.success('配置已导出');
    } catch {
      // 全局拦截器已提示错误
    }
  };

  const handleImportConfig = async (file: File) => {
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        message.error('配置内容格式不正确（应为 JSON 对象）');
        return false;
      }
      const res = await request.post<{ message: string; fields: number }>(
        '/files/config/import',
        parsed,
      );
      message.success(`${res.message}（${res.fields} 项字段）`);
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      message.error(detail ? `导入失败: ${detail}` : '导入失败，请检查 JSON 内容');
    }
    return false;
  };

  // ── 面包屑 ────────────────────────────────────────────────
  const crumbs = [
    { title: '项目根', onClick: () => load('') },
    ...currentPath
      .split('/')
      .filter(Boolean)
      .map((seg, idx, arr) => ({
        title: seg,
        onClick: () => load(arr.slice(0, idx + 1).join('/')),
      })),
  ];

  const columns = [
    {
      title: '名称',
      dataIndex: 'name',
      key: 'name',
      render: (_: string, record: FileEntry) => (
        <span
          style={{ cursor: record.is_dir ? 'pointer' : 'default' }}
          onClick={() => record.is_dir && load(record.path)}
        >
          {record.is_dir ? (
            <FolderOutlined style={{ color: '#f5a623', marginRight: 8 }} />
          ) : (
            <FileOutlined style={{ color: '#667eea', marginRight: 8 }} />
          )}
          {record.name}
        </span>
      ),
    },
    {
      title: '大小',
      dataIndex: 'size',
      key: 'size',
      width: 120,
      render: (_: number, record: FileEntry) => (record.is_dir ? '-' : formatSize(record.size)),
    },
    {
      title: '修改时间',
      dataIndex: 'mtime',
      key: 'mtime',
      width: 170,
    },
    {
      title: '操作',
      key: 'action',
      width: 200,
      render: (_: string, record: FileEntry) => (
        <Space>
          {!record.is_dir && isEditable(record) && (
            <Button
              type="link"
              size="small"
              icon={<EditOutlined />}
              onClick={() =>
                setEditingEntry({ name: record.name, path: record.path })
              }
            >
              编辑
            </Button>
          )}
          {!record.is_dir && (
            <Button
              type="link"
              size="small"
              icon={<DownloadOutlined />}
              onClick={() => handleDownload(record)}
            >
              下载
            </Button>
          )}
          <Popconfirm
            title={`确认删除 ${record.name}？`}
            description={record.is_dir ? '仅可删除空目录' : '删除后不可恢复'}
            onConfirm={() => handleDelete(record)}
            okButtonProps={{ danger: true }}
          >
            <Button type="link" size="small" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, flex: 1, minHeight: 0 }}>
      <Card size="small" title="配置备份">
        <Space direction="vertical" style={{ width: '100%' }}>
          <Paragraph type="secondary" style={{ margin: 0 }}>
            导出当前全部可写配置（config/settings.json，含 API Key 等敏感值，请妥善保管）；导入后自动校验并热重载，
            校验失败会回滚到导入前状态。
          </Paragraph>
          <Space>
            <Button icon={<CloudDownloadOutlined />} onClick={handleExportConfig}>
              导出配置
            </Button>
            <Upload
              accept=".json,application/json"
              showUploadList={false}
              beforeUpload={handleImportConfig}
            >
              <Button icon={<CloudUploadOutlined />}>导入配置</Button>
            </Upload>
          </Space>
        </Space>
      </Card>

      <Card
        size="small"
        title="文件管理"
        style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}
        styles={{ body: { flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' } }}
        extra={
          <Space>
            <Upload showUploadList={false} beforeUpload={handleUpload}>
              <Button
                type="primary"
                size="small"
                icon={<UploadOutlined />}
                loading={uploading}
              >
                上传文件
              </Button>
            </Upload>
            <Button size="small" icon={<ReloadOutlined />} onClick={() => load(currentPath)}>
              刷新
            </Button>
          </Space>
        }
      >
        <Breadcrumb items={crumbs} style={{ marginBottom: 12 }} />
        <Table<FileEntry>
          rowKey="path"
          columns={columns}
          dataSource={items}
          loading={loading}
          size="small"
          pagination={false}
          locale={{ emptyText: <Text type="secondary">空目录</Text> }}
        />
      </Card>

      <EditorModal
        entry={editingEntry}
        onClose={() => setEditingEntry(null)}
        onSaved={() => load(currentPath)}
      />
    </div>
  );
};

export default Files;
