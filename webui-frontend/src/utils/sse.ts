// webui-frontend/src/utils/sse.ts
/**
 * fetch 版 SSE 客户端。
 *
 * EventSource 无法携带 Authorization header（本 WebUI 的 verify_admin 依赖
 * Bearer JWT），故用 fetch + ReadableStream 手动解析 SSE 帧：
 *  - 事件块以空行（\n\n）分隔
 *  - 只处理 `data: ` 字段（忽略 event:/id:/注释）
 *
 * @param url  SSE 端点地址（相对路径，基于 Vite base）
 * @param token  Bearer token
 * @param onData 每收到一个 data 字段回调一次
 * @param onError 连接/解析错误回调（正常 abort 不触发）
 * @returns 断开函数（AbortController.abort）
 */
export const connectSSE = (
  url: string,
  token: string,
  onData: (payload: string) => void,
  onError?: (err: unknown) => void,
): (() => void) => {
  const controller = new AbortController();

  (async () => {
    try {
      const resp = await fetch(url, {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
      });
      if (!resp.ok || !resp.body) {
        throw new Error(`SSE 连接失败: HTTP ${resp.status}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let sep: number;
        while ((sep = buffer.indexOf('\n\n')) >= 0) {
          const block = buffer.slice(0, sep);
          buffer = buffer.slice(sep + 2);
          for (const line of block.split('\n')) {
            if (line.startsWith('data: ')) {
              onData(line.slice(6));
            }
          }
        }
      }
    } catch (err) {
      if (!controller.signal.aborted) onError?.(err);
    }
  })();

  return () => controller.abort();
};
