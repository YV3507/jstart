// src/services/meme.ts
// 表情包管理相关 API 封装
// - 类型统一从 ../types 导入
// - 所有方法返回 Promise，使用泛型消除类型断言

import request from '../utils/request';
import type { MemeListResponse } from '../types';

/** 获取表情包分页列表 */
export const getMemeList = (params: { page: number; page_size: number; tag?: string }) => {
  return request.get<MemeListResponse>('/meme/list', { params });
};

/** 上传新表情包（FormData） */
export const uploadMeme = (formData: FormData) => {
  return request.post<{ id: number; tags: string[] }>('/meme/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};

/** 修改表情包标签 */
export const updateMemeTags = (id: number, tags: string[]) => {
  return request.put<{ message: string }>(`/meme/${id}/tags`, { tags });
};

/** 删除表情包 */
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