import request from '../utils/request';

export interface MfaceMapping {
  emoji_package_id: string;
  emoji_id: string;
  key: string;
  summary: string;
}

export interface EmojiListResponse {
  mappings: Record<string, string>;
  total: number;
}

export interface MfaceListResponse {
  mappings: Record<string, MfaceMapping>;
  total: number;
}

export interface FaceValue {
  id: number;
  preview_url: string;
}

export interface FaceListResponse {
  mappings: Record<string, FaceValue>;
  total: number;
}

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
