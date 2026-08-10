// webui-frontend/src/services/memory.ts
/**
 * 记忆管理模块 API 封装。
 *
 * 提供 WebUI 管理后台的记忆浏览、搜索、编辑、删除功能接口。
 * 后端支持按会话、关键词、角色等维度过滤记忆条目。
 */
import request from '../utils/request';
import type { ConversationInfo, MemoryListResponse } from '../types';

/**
 * 获取所有会话 ID 列表及每个会话的消息条数统计。
 * @returns 按最后活跃时间降序排列的会话信息数组
 */
export const getConversations = () =>
  request.get<ConversationInfo[]>('/memory/conversations');

/**
 * 分页查询记忆条目。
 * @param params - 查询参数
 * @param params.conversation_id - 限定会话 ID（不传则查所有）
 * @param params.page - 页码（从 1 开始）
 * @param params.page_size - 每页条数
 * @param params.keyword - 关键词过滤
 * @param params.role - 角色过滤（"user" / "assistant"）
 * @returns 分页后的记忆列表及总数
 */
export const getMemoryList = (params: {
  conversation_id?: string;
  page?: number;
  page_size?: number;
  keyword?: string;
  role?: string;
}) => request.get<MemoryListResponse>('/memory/', { params });

/**
 * 获取记忆时间线（按时间降序排列，内容截断至100字符）。
 * @param params - 查询参数
 * @param params.conversation_id - 可选，限定会话
 * @param params.limit - 返回条数（1-200，默认50）
 * @returns 时间线条目列表及总数
 */
export const getMemoryTimeline = (params?: {
  conversation_id?: string;
  limit?: number;
}) => request.get<{
  items: {
    id: string;
    content: string;
    role: string;
    source_type: string;
    timestamp: number;
    date: string;
  }[];
  total: number;
}>('/memory/timeline', { params });

/**
 * 删除单条记忆条目。
 * @param memoryId - 记忆条目 ID
 * @returns 操作结果消息
 */
export const deleteMemory = (memoryId: string) =>
  request.delete<{ message: string }>(`/memory/${memoryId}`);

/**
 * 更新记忆条目的文本内容。
 * @param memoryId - 记忆条目 ID
 * @param content - 新的文本内容
 * @returns 操作结果消息
 */
export const updateMemory = (memoryId: string, content: string) =>
  request.put<{ message: string }>(`/memory/${memoryId}`, { content });