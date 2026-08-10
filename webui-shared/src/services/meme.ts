// webui-frontend/src/services/meme.ts
/**
 * 表情包管理相关 API 封装
 * - 类型统一从 ../types 导入
 * - 所有方法返回 Promise，使用泛型消除类型断言
 */
import request from '../utils/request';
import type { MemeListResponse } from '../types';

/**
 * 分页查询表情包列表。
 * @param params - 查询参数
 * @param params.page - 页码（从 1 开始）
 * @param params.page_size - 每页条数
 * @param params.tag - 可选，按标签过滤
 * @returns 表情包列表和总数
 */
export const getMemeList = (params: { page: number; page_size: number; tag?: string }) => {
  return request.get<MemeListResponse>('/meme/list', { params });
};

/**
 * 上传新表情包图片。
 * @param formData - 包含图片文件和可选标签的 FormData
 * @returns 新建表情包的 ID 和标签列表
 */
export const uploadMeme = (formData: FormData) => {
  return request.post<{ id: number; tags: string[] }>('/meme/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};

/**
 * 覆盖更新表情包的标签列表。
 * @param id - 表情包 ID
 * @param tags - 新标签列表（全覆盖替换）
 * @returns 操作结果消息
 */
export const updateMemeTags = (id: number, tags: string[]) => {
  return request.put<{ message: string }>(`/meme/${id}/tags`, { tags });
};

/**
 * 删除表情包记录及磁盘文件。
 * @param id - 表情包 ID
 * @returns 操作结果消息
 */
export const deleteMeme = (id: number) => {
  return request.delete<{ message: string }>(`/meme/${id}`);
};

/**
 * 根据文件路径获取表情包原始图片（Blob）
 * @param filePath 文件绝对路径
 * @returns 图片 Blob 对象
 */
export const getMemeImage = (filePath: string): Promise<Blob> => {
  return request.get<Blob>('/meme/image', {
    params: { path: filePath },
    responseType: 'blob',
  });
};