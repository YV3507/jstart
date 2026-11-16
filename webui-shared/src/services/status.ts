// webui-shared/src/services/status.ts
/**
 * 系统状态接口封装
 * - 获取机器人运行状态、系统资源、日志
 * - 获取各协议层在线状态（协议监测页轮询）
 * - 支持 logs_limit 参数控制返回日志条数
 */
import request from '../utils/request';
import type { ProtocolStatus, SystemStatus } from '../types';

/**
 * 获取系统状态
 * @param params - 可选查询参数，如 { logs_limit: number }
 * @returns Promise<SystemStatus>
 */
export const getStatus = (params?: { logs_limit?: number }): Promise<SystemStatus> => {
  return request.get<SystemStatus>('/status/', { params });
};

/**
 * 获取各协议层在线状态快照（轻量，不包含系统资源与日志）
 * @returns Promise<{ protocols: ProtocolStatus[]; generated_at: string }>
 */
export const getProtocols = (): Promise<{
  protocols: ProtocolStatus[];
  generated_at: string;
}> => {
  return request.get<{ protocols: ProtocolStatus[]; generated_at: string }>(
    '/status/protocols',
  );
};
