// webui-mobile/src/pages/MemeManage/index.tsx
/**
 * 表情包管理（移动端版）
 * - 列表 + 下拉加载更多 + 标签筛选
 * - 上传新表情包（Popup 表单 + ImageUploader）
 * - 修改标签 / 删除（Popup / Dialog）
 * - 点击条目预览大图（blob 接口按需加载）
 */

import React, { useState, useEffect, useCallback } from 'react';
import {
  List,
  Tag,
  SearchBar,
  Dialog,
  Form,
  Input,
  ImageUploader,
  InfiniteScroll,
  Toast,
  SpinLoading,
  Popup,
  Button,
} from 'antd-mobile';
import type { ImageUploadItem } from 'antd-mobile/es/components/image-uploader';
import {
  getMemeList,
  uploadMeme,
  updateMemeTags,
  deleteMeme,
  getMemeImage,
} from '@shared/services/meme';
import type { MemeItem } from '@shared/types';
import { isNativePlatform } from '../../native';
import { uploadMemeNative } from '../../native/upload';

const MemeManage: React.FC = () => {
  const [data, setData] = useState<MemeItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [tagFilter, setTagFilter] = useState<string | undefined>();

  // 上传弹层
  const [uploadVisible, setUploadVisible] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [fileItems, setFileItems] = useState<ImageUploadItem[]>([]);

  // 编辑弹层
  const [editVisible, setEditVisible] = useState(false);
  const [editForm] = Form.useForm();
  const [currentMeme, setCurrentMeme] = useState<MemeItem | null>(null);

  // 图片预览
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  const pageRef = React.useRef(1);
  // 请求序号：筛选/翻页切换时丢弃旧响应，避免 stale response 覆盖新数据
  const fetchSeqRef = React.useRef(0);

  const fetchPage = useCallback(async (p: number, append: boolean, tag?: string): Promise<boolean> => {
    const seq = ++fetchSeqRef.current;
    setLoading(true);
    try {
      const res = await getMemeList({ page: p, page_size: 20, tag });
      if (seq !== fetchSeqRef.current) return false;
      if (append) {
        setData((prev) => [...prev, ...res.items]);
      } else {
        setData(res.items);
      }
      setHasMore(p * 20 < res.total);
      return true;
    } catch {
      if (seq !== fetchSeqRef.current) return false;
      Toast.show({ icon: 'fail', content: '加载失败' });
      return false;
    } finally {
      // 仅最新请求负责 loading 状态，避免旧请求提前清除新请求的 loading
      if (seq === fetchSeqRef.current) setLoading(false);
    }
  }, []);

  // 首次加载 / 筛选变化时重置
  useEffect(() => {
    pageRef.current = 1;
    fetchPage(1, false, tagFilter);
  }, [tagFilter, fetchPage]);

  const loadMore = async () => {
    if (loading) return;
    const next = pageRef.current + 1;
    const ok = await fetchPage(next, true, tagFilter);
    // 仅成功后推进页码：失败时保留当前页，避免缺页空洞
    if (ok) pageRef.current = next;
  };

  const handlePreview = async (filePath: string) => {
    setPreviewLoading(true);
    try {
      const blob = await getMemeImage(filePath);
      const url = URL.createObjectURL(blob);
      setPreviewUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return url;
      });
    } catch {
      Toast.show({ icon: 'fail', content: '加载图片失败' });
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleUpload = async (values: { tags?: string }) => {
    const file = fileItems[0]?.extra as File | undefined;
    if (!file) {
      Toast.show('请上传图片');
      return;
    }
    setUploading(true);
    try {
      if (isNativePlatform()) {
        // APK：走 JstartHttp 的 multipart 编码，避开 CapacitorHttp 对 FormData 的桥接差异
        await uploadMemeNative(file, values.tags || '');
      } else {
        const formData = new FormData();
        formData.append('file', file);
        formData.append('tags', values.tags || '');
        await uploadMeme(formData);
      }
      Toast.show({ icon: 'success', content: '添加成功' });
      setUploadVisible(false);
      setFileItems([]);
      pageRef.current = 1;
      await fetchPage(1, false, tagFilter);
    } catch {
      Toast.show({ icon: 'fail', content: '添加失败' });
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = (meme: MemeItem) => {
    Dialog.confirm({
      content: `确定删除 ID #${meme.id} 吗？`,
      confirmText: '删除',
      onConfirm: async () => {
        try {
          await deleteMeme(meme.id);
          Toast.show({ icon: 'success', content: '删除成功' });
          pageRef.current = 1;
          await fetchPage(1, false, tagFilter);
        } catch {
          Toast.show({ icon: 'fail', content: '删除失败' });
        }
      },
    });
  };

  const openEdit = (meme: MemeItem) => {
    setCurrentMeme(meme);
    editForm.setFieldsValue({ tags: meme.tags.join(',') });
    setEditVisible(true);
  };

  const handleEdit = async (values: { tags: string }) => {
    if (!currentMeme) return;
    const tags = values.tags.split(',').map((t) => t.trim()).filter(Boolean);
    try {
      await updateMemeTags(currentMeme.id, tags);
      Toast.show({ icon: 'success', content: '标签更新成功' });
      setEditVisible(false);
      setData((prev) =>
        prev.map((m) => (m.id === currentMeme.id ? { ...m, tags } : m)),
      );
    } catch {
      Toast.show({ icon: 'fail', content: '更新失败' });
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* 工具栏 */}
      <div style={{ padding: 12, display: 'flex', gap: 8 }}>
        <div style={{ flex: 1 }}>
          <SearchBar
            placeholder="输入标签筛选"
            onSearch={(v) => setTagFilter(v || undefined)}
            onClear={() => setTagFilter(undefined)}
          />
        </div>
        <Button
          color="primary"
          size="small"
          onClick={() => setUploadVisible(true)}
          style={{ flexShrink: 0 }}
        >
          上传
        </Button>
      </div>

      {/* 列表 */}
      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: '0 12px' }}>
        {data.length === 0 && !loading ? (
          <div style={{ textAlign: 'center', color: '#999', padding: '60px 0' }}>
            暂无表情包
          </div>
        ) : (
          <List style={{ '--border-top': 'none' } as React.CSSProperties}>
            {data.map((meme) => (
              <List.Item
                key={meme.id}
                prefix={
                  <div
                    style={{
                      width: 40,
                      height: 40,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      background: 'linear-gradient(135deg,#667eea,#764ba2)',
                      borderRadius: 8,
                      fontSize: 12,
                      color: '#fff',
                      fontWeight: 600,
                      flexShrink: 0,
                    }}
                  >
                    #{meme.id}
                  </div>
                }
                description={
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 4 }}>
                    {meme.tags.length > 0 ? (
                      meme.tags.map((tag) => (
                        <Tag key={tag} color="primary" fill="outline">
                          {tag}
                        </Tag>
                      ))
                    ) : (
                      <span style={{ color: '#bbb', fontSize: 12 }}>无标签</span>
                    )}
                  </div>
                }
                onClick={() => handlePreview(meme.file_path)}
                extra={
                  <div
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: 'flex-end',
                      gap: 6,
                    }}
                    onClick={(e) => e.stopPropagation()}
                  >
                    <span style={{ fontSize: 12, color: '#999' }}>
                      使用 {meme.usage_count ?? 0} 次
                    </span>
                    <div style={{ display: 'flex', gap: 10 }}>
                      <span
                        onClick={() => openEdit(meme)}
                        style={{ color: '#667eea', fontSize: 13 }}
                      >
                        编辑
                      </span>
                      <span
                        onClick={() => handleDelete(meme)}
                        style={{ color: '#ff3141', fontSize: 13 }}
                      >
                        删除
                      </span>
                    </div>
                  </div>
                }
              >
                表情包 #{meme.id}
              </List.Item>
            ))}
          </List>
        )}
        <InfiniteScroll loadMore={loadMore} hasMore={hasMore}>
          {loading ? (
            <div style={{ textAlign: 'center', padding: 12 }}>
              <SpinLoading />
            </div>
          ) : null}
        </InfiniteScroll>
      </div>

      {/* 上传弹层 */}
      <Popup
        visible={uploadVisible}
        onMaskClick={() => setUploadVisible(false)}
        bodyStyle={{ borderTopLeftRadius: 16, borderTopRightRadius: 16 }}
      >
        <div style={{ padding: 16 }}>
          <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>
            新增表情包
          </div>
          <ImageUploader
            value={fileItems}
            onChange={(items) => setFileItems(items)}
            upload={async (file) => ({
              url: URL.createObjectURL(file),
              extra: file,
            })}
            maxCount={1}
            accept="image/*"
          />
          <Form
            layout="vertical"
            onFinish={handleUpload}
            style={{ marginTop: 12 }}
          >
            <Form.Item name="tags" label="标签（多个用英文逗号分隔）">
              <Input placeholder="例如：开心,猫,表情包" clearable />
            </Form.Item>
            <Button
              block
              color="primary"
              size="large"
              type="submit"
              loading={uploading}
            >
              提交
            </Button>
          </Form>
        </div>
      </Popup>

      {/* 编辑标签弹层 */}
      <Popup
        visible={editVisible}
        onMaskClick={() => setEditVisible(false)}
        bodyStyle={{ borderTopLeftRadius: 16, borderTopRightRadius: 16 }}
      >
        <div style={{ padding: 16 }}>
          <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>
            修改标签
          </div>
          <Form
            form={editForm}
            layout="vertical"
            onFinish={handleEdit}
          >
            <Form.Item name="tags" label="标签（多个用英文逗号分隔）">
              <Input placeholder="多个标签用英文逗号分隔" clearable />
            </Form.Item>
            <Button block color="primary" size="large" type="submit">
              保存
            </Button>
          </Form>
        </div>
      </Popup>

      {/* 图片预览 */}
      {previewUrl && (
        <div
          onClick={() => {
            URL.revokeObjectURL(previewUrl);
            setPreviewUrl(null);
          }}
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.85)',
            zIndex: 1000,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <img
            src={previewUrl}
            alt="预览"
            style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }}
          />
          {previewLoading && (
            <SpinLoading style={{ position: 'absolute', color: '#fff' }} />
          )}
        </div>
      )}
    </div>
  );
};

export default MemeManage;
