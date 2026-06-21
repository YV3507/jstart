// src/services/memory.ts
// 记忆管理模块 API 封装
import request from '../utils/request';
import type { ConversationInfo, MemoryListResponse } from '../types';

/** 获取所有会话 ID 及统计 */
export const getConversations = () =>
  request.get<ConversationInfo[]>('/memory/conversations');

/** 分页查询记忆列表 */
export const getMemoryList = (params: {
  conversation_id?: string;
  page?: number;
  page_size?: number;
  keyword?: string;
  role?: string;
}) => request.get<MemoryListResponse>('/memory/', { params });

/** 删除单条记忆 */
export const deleteMemory = (memoryId: string) =>
  request.delete<{ message: string }>(`/memory/${memoryId}`);

/** 更新记忆内容 */
export const updateMemory = (memoryId: string, content: string) =>
  request.put<{ message: string }>(`/memory/${memoryId}`, { content });