// src/hooks/useStatus.ts
// 获取系统状态的 Hook（安全限制：禁止无限制获取全部日志）
// - 自动轮询 /status/ 接口（默认 10 秒间隔）
// - 返回 status、loading、error 状态
// - 组件卸载时自动清除定时器
// - 强制最小 logsLimit 为 200，防止客户端意外请求全部日志导致性能问题

import { useEffect, useState, useCallback } from 'react';
import { getStatus } from '../services/status';
import type { SystemStatus } from '../types';

interface UseStatusOptions {
  interval?: number;    // 轮询间隔，默认 10000 ms
  logsLimit?: number;   // 期望获取的日志条数，内部会强制安全最小值 200
}

interface UseStatusReturn {
  status: SystemStatus | null;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

/** 安全最小日志条数，防止全量请求导致服务端压力过大 */
const SAFE_MIN_LOGS_LIMIT = 200;

export const useStatus = (options: UseStatusOptions = {}): UseStatusReturn => {
  const { interval = 10000, logsLimit } = options;

  // 安全修正：如果传入的值 <= 0 或未定义，使用默认 200
  const safeLogsLimit = !logsLimit || logsLimit <= 0 ? SAFE_MIN_LOGS_LIMIT : logsLimit;

  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    try {
      setError(null);
      const params = { logs_limit: safeLogsLimit };
      const data = await getStatus(params);
      setStatus(data);
    } catch (err) {
      console.error('获取状态失败:', err);
      setError('获取状态失败');
    } finally {
      setLoading(false);
    }
  }, [safeLogsLimit]);

  useEffect(() => {
    fetchStatus();
    const timer = setInterval(fetchStatus, interval);
    return () => clearInterval(timer);
  }, [fetchStatus, interval]);

  return { status, loading, error, refresh: fetchStatus };
};