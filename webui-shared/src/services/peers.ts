// webui-shared/src/services/peers.ts
/**
 * 「最近消息来源」接口封装。
 *
 * 来源由后端在入站消息处理的最前端记录（权限过滤之前），因此未通过白名单
 * 的群/用户也会出现在这里——这正是管理员添加白名单时最需要的场景。
 */
import request from '../utils/request';
import type { PeerImportResponse, PeerListResponse } from '../types/peers';

export interface ListPeersParams {
  platform?: string;
  kind?: 'user' | 'group';
  q?: string;
  limit?: number;
}

/** 列出最近来源（可按平台/类型/关键词过滤） */
export const listPeers = (params: ListPeersParams = {}) =>
  request.get<PeerListResponse>('/peers/', { params });

/** 从记忆库既有会话兜底导入来源（名称未知） */
export const importPeersFromMemory = () =>
  request.post<PeerImportResponse>('/peers/import-memory');

/** 设置来源别名（仅 WebUI 展示用） */
export const setPeerAlias = (peerId: string, alias: string) =>
  request.post(`/peers/${encodeURIComponent(peerId)}/alias`, { alias });

/** 删除单条来源记录（不修改配置列表） */
export const deletePeer = (peerId: string) =>
  request.delete(`/peers/${encodeURIComponent(peerId)}`);

/** 清空来源记录（不修改配置列表） */
export const clearPeers = () => request.post('/peers/clear');
