// src/services/config.ts
import request from '../utils/request';
import type { ConfigResponse, ApiKeyUpdateResponse } from '../types';

/** 获取配置页面完整元数据（sections + items） */
export const getConfigs = () => request.get<ConfigResponse>('/config/');

/** 更新普通配置（read_write 可见性），返回 { message, warnings } */
export const updateConfigs = (updates: Record<string, any>) =>
  request.put<{ message: string; warnings: string[] }>('/config/', updates);

/** 更新 API Key 类配置（write_only 可见性），返回 { message, updated_fields, warnings } */
export const updateApiKeys = (updates: Record<string, any>) =>
  request.put<ApiKeyUpdateResponse>('/config/apikeys', updates);
