// webui-frontend/src/hooks/useStatus.ts
/**
 * 系统状态获取 Hook。
 *
 * 自动轮询 /status/ 接口获取机器人运行状态和日志，
 * 组件卸载时自动清除定时器。
 *
 * 安全限制：强制最小 logsLimit 为 200，防止客户端意外请求全部日志导致性能问题。
 *
 * 使用方式：
 *   const { status, loading, error, refresh } = useStatus({ interval: 5000 });
 */

import { useEffect, useState, useCallback } from 'react';
import { getStatus } from '@shared/services/status';
import type { SystemStatus } from '@shared/types';

/** useStatus 配置选项 */
interface UseStatusOptions {
  /** 轮询间隔（毫秒），默认 10000 */
  interval?: number;
  /** 期望获取的日志条数，内部会强制安全最小值 200 */
  logsLimit?: number;
  /** 是否启用轮询（默认 true）。置 false 时不再发请求，用于其他视图占用时省资源 */
  enabled?: boolean;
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
  const { interval = 10000, logsLimit, enabled = true } = options;

  // 安全修正：如果传入的值 <= 0 或未定义，使用默认 200
  const safeLogsLimit = !logsLimit || logsLimit <= 0 ? SAFE_MIN_LOGS_LIMIT : logsLimit;

  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    try {
      const params = { logs_limit: safeLogsLimit };
      const data = await getStatus(params);
      setStatus(data);
      // 成功时清除错误；React 对相同值不触发重渲染，
      // 持续故障期间错误字符串保持同值，不会每轮重复弹提示
      setError(null);
    } catch (err) {
      console.error('获取状态失败:', err);
      setError('获取状态失败');
    } finally {
      setLoading(false);
    }
  }, [safeLogsLimit]);

  useEffect(() => {
    if (!enabled) return;
    fetchStatus();
    const timer = setInterval(fetchStatus, interval);
    return () => clearInterval(timer);
  }, [fetchStatus, interval, enabled]);

  return { status, loading, error, refresh: fetchStatus };
};