// webui-shared/src/services/agent.ts
/**
 * Agent 运行观测接口封装
 * - 聚合 logs/agent.log（LLM 调用、工具调用、回复三态、兜底、token）
 * - 支持窗口（分钟）、会话排行条数、最近会话条数参数
 */
import request from '../utils/request';
import type { AgentStats } from '../types';

/** 获取 Agent 运行观测数据 */
export const getAgentStats = (params?: {
  window_minutes?: number;
  conversations?: number;
  recent?: number;
}): Promise<AgentStats> => {
  return request.get<AgentStats>('/agent/stats', { params });
};
