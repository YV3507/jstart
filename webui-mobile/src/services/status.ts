// webui-frontend/src/services/status.ts
/**
 * 系统状态接口封装
 * - 获取机器人运行状态、系统资源、日志
 * - 支持 logs_limit 参数控制返回日志条数
 */
import request from '../utils/request';
import type { SystemStatus } from '../types';

/**
 * 获取系统状态
 * @param params - 可选查询参数，如 { logs_limit: number }
 * @returns Promise<SystemStatus>
 */
export const getStatus = (params?: { logs_limit?: number }): Promise<SystemStatus> => {
  return request.get<SystemStatus>('/status/', { params });
};