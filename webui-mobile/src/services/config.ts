// webui-frontend/src/services/config.ts
/**
 * 系统配置接口封装。
 *
 * 提供配置页面所需的完整元数据获取、普通配置更新和 API Key 更新接口。
 * 所有接口自动携带 JWT Token，使用泛型消除手动类型断言。
 */
import request from '../utils/request';
import type { ConfigResponse, ApiKeyUpdateResponse } from '../types';

/**
 * 获取配置页面完整元数据。
 * @returns sections（Tab + Card 层级结构）和 items（字段元数据字典）
 */
export const getConfigs = () => request.get<ConfigResponse>('/config/');

/**
 * 更新普通配置项（read_write 可见性）。
 * @param updates - 字段名→值的字典
 * @returns 操作消息和可能的警告列表
 */
export const updateConfigs = (updates: Record<string, any>) =>
  request.put<{ message: string; warnings: string[] }>('/config/', updates);

/**
 * 更新 API Key 类配置项（write_only 可见性）。
 * 写入后立即生效，读取时返回脱敏值。
 * @param updates - 字段名→值的字典
 * @returns 操作消息、已更新字段列表和警告列表
 */
export const updateApiKeys = (updates: Record<string, any>) =>
  request.put<ApiKeyUpdateResponse>('/config/apikeys', updates);
