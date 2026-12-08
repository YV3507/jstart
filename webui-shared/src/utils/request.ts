// webui-shared/src/utils/request.ts
/**
 * Axios 实例与拦截器（桌面端 / 移动端共享）。
 *
 * 设计要点：
 *  - baseURL 每次请求动态计算：优先读取 localStorage 中用户配置的服务器地址
 *    （SERVER_URL_KEY，APK 分发场景登录页写入），否则回退静态路径
 *    （生产 /webui/api 同源代理，开发 Vite 代理 /api）。
 *  - 错误提示不直接依赖任一 UI 库：各端入口调用 configureApiClient 注入
 *    自己的通知实现（antd message / antd-mobile Toast），默认仅 console。
 *  - 401 处理：清除 token 并延迟重定向到 /login（登录接口自身 401 除外）。
 */

import axios from 'axios';
import type { AxiosRequestConfig } from 'axios';

/** localStorage 中服务器地址的存储键 */
export const SERVER_URL_KEY = 'serverUrl';

/** 当前生效的 API 基地址（每次请求动态计算，支持运行时切换服务器） */
export function getApiBase(): string {
  const rootUrl = localStorage.getItem(SERVER_URL_KEY)?.trim();
  if (rootUrl && /^https?:\/\//i.test(rootUrl)) {
    return rootUrl.replace(/\/+$/, '') + '/webui/api';
  }
  // import.meta.env 的完整类型由各端（frontend/mobile 的 vite/client）提供，
  // shared 自身不依赖 vite，故通过类型断言访问，避免引入 vite/client 类型定义
  const metaEnv = (import.meta as ImportMeta & {
    env?: { VITE_API_BASE?: string; PROD?: boolean };
  }).env;
  return (
    metaEnv?.VITE_API_BASE ||
    (metaEnv?.PROD ? '/webui/api' : '/api')
  );
}

/** 保存服务器地址。地址变更后旧服务器的 token 已失效，一并清除。 */
export async function saveServerUrl(url: string): Promise<void> {
  const trimmed = url.trim();
  if (trimmed) {
    localStorage.setItem(SERVER_URL_KEY, trimmed);
  } else {
    localStorage.removeItem(SERVER_URL_KEY);
  }
  // 地址变更后旧服务器的 token 失效；安全存储与 legacy localStorage 一并清理
  try {
    await tokenClearer();
  } catch {
    // 清除失败不阻断地址保存
  }
  localStorage.removeItem('token');
}

/** 错误通知注入点（无 UI 依赖，默认 console 兜底） */
let notifyError: (msg: string) => void = (msg) => console.warn(msg);

/** token 读取/清除注入点：桌面端默认 localStorage；APK 可改为 Keystore 安全存储 */
type TokenProvider = () => string | null | Promise<string | null>;
type TokenClearer = () => void | Promise<void>;

let tokenProvider: TokenProvider = () => localStorage.getItem('token');
let tokenClearer: TokenClearer = () => localStorage.removeItem('token');

/** 各端入口调用：注入自己的错误提示与 token 存储实现 */
export function configureApiClient(options: {
  notifyError?: (msg: string) => void;
  tokenProvider?: TokenProvider;
  tokenClearer?: TokenClearer;
}): void {
  if (options.notifyError) notifyError = options.notifyError;
  if (options.tokenProvider) tokenProvider = options.tokenProvider;
  if (options.tokenClearer) tokenClearer = options.tokenClearer;
}

/**
 * 覆盖 Axios 传输适配器。
 * 移动端原生平台注入 CapacitorHttp：WebView 跨源 XHR 受 CORS 限制，
 * 而原生网络请求不受 CORS 约束，可连接任意配置的 Jstart 服务器地址。
 */
export function setHttpAdapter(adapter: unknown): void {
  request.defaults.adapter = adapter as NonNullable<typeof request.defaults.adapter>;
}

const request = axios.create({
  // 全局超时兜底：后端挂起时避免 loading 永不结束（测试类接口后端另有自己的超时）
  timeout: 15000,
});

// 请求拦截器：动态注入 baseURL + Token
request.interceptors.request.use(async config => {
  config.baseURL = getApiBase();
  const token = await tokenProvider();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// 响应拦截器：成功时直接返回 response.data，失败时处理各类错误状态码
request.interceptors.response.use(
  (response) => {
    return response.data;
  },
  async error => {
    const status = error.response?.status;

    if (status === 401) {
      const url: string = error.config?.url || '';
      // 登录接口的 401 是业务失败（密码错误/账号无效/锁定），由调用方处理，
      // 不触发"登录过期"全局提示与跳转
      if (!url.includes('/auth/login')) {
        // Token 过期/无效 → 清除登录态并重定向（安全存储可能为异步）
        try {
          await tokenClearer();
        } catch {
          // 清除失败仍继续跳转，避免卡在过期页
        }
        notifyError('登录已过期，请重新登录');
        // 延迟跳转前再次确认：若用户在窗口期内已重新登录，则不再强制跳转
        setTimeout(() => {
          void (async () => {
            try {
              const remaining = await tokenProvider();
              if (!remaining) {
                window.location.href = '/login';
              }
            } catch {
              // token 读取失败时保守跳转
              window.location.href = '/login';
            }
          })();
        }, 800);
      }
    } else if (status === 429) {
      notifyError('请求过于频繁，请稍后重试');
    } else if (status === 413) {
      notifyError('请求内容过大，请减小文件大小后重试');
    } else if (status === 502) {
      notifyError('后端服务暂时不可用（502 Bad Gateway）');
    } else if (status === 504) {
      notifyError('请求超时（504 Gateway Timeout）');
    }

    return Promise.reject(error);
  }
);

// 由于拦截器改变了实际的返回值（从 AxiosResponse 变为 response.data），
// TypeScript 默认的类型签名无法自动跟踪这种变化。
// 此处通过类型断言，让调用方可以安全地使用 request.get<MyType>(...) 并获得 Promise<MyType>
interface TypedAxiosInstance {
  get<T = any>(url: string, config?: AxiosRequestConfig): Promise<T>;
  post<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T>;
  put<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T>;
  delete<T = any>(url: string, config?: AxiosRequestConfig): Promise<T>;
}

export default request as TypedAxiosInstance;
