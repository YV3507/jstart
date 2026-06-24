// webui-frontend/src/services/expression.ts
/**
 * 表情映射管理 API 封装。
 *
 * 提供三类表情映射（Emoji / Mface / Face）的增删查改接口，
 * 每个映射由文本标签关联到对应的表情值。
 */

import request from '../utils/request';

/** 小表情（mface）映射定义 */
export interface MfaceMapping {
  emoji_package_id: string;
  emoji_id: string;
  key: string;
  summary: string;
}

/** Emoji 映射列表响应 */
export interface EmojiListResponse {
  mappings: Record<string, string>;
  total: number;
}

/** Mface 映射列表响应 */
export interface MfaceListResponse {
  mappings: Record<string, MfaceMapping>;
  total: number;
}

/** 大表情值 */
export interface FaceValue {
  id: number;
  preview_url: string;
}

/** Face 映射列表响应 */
export interface FaceListResponse {
  mappings: Record<string, FaceValue>;
  total: number;
}

/** 通用操作响应 */
export interface ExpressionActionResponse {
  message: string;
}

// ---- Emoji ----
export const getEmojiMappings = () => request.get<EmojiListResponse>('/expression/emoji/list');

export const setEmojiMapping = (key: string, data: { emoji: string }) =>
  request.put<ExpressionActionResponse>(`/expression/emoji/${key}`, data);

export const deleteEmojiMapping = (key: string) =>
  request.delete<ExpressionActionResponse>(`/expression/emoji/${key}`);

// ---- Mface ----
export const getMfaceMappings = () => request.get<MfaceListResponse>('/expression/mface/list');

export const setMfaceMapping = (key: string, data: { emoji_package_id: string; emoji_id: string; summary?: string }) =>
  request.put<ExpressionActionResponse>(`/expression/mface/${key}`, data);

export const deleteMfaceMapping = (key: string) =>
  request.delete<ExpressionActionResponse>(`/expression/mface/${key}`);

// ---- Face ----
export const getFaceMappings = () => request.get<FaceListResponse>('/expression/face/list');

export const setFaceMapping = (key: string, data: { id: number }) =>
  request.put<ExpressionActionResponse>(`/expression/face/${key}`, data);

export const deleteFaceMapping = (key: string) =>
  request.delete<ExpressionActionResponse>(`/expression/face/${key}`);
