// webui-mobile/src/utils/request.ts
/**
 * Axios 实例与拦截器（移动端版）
 * - 服务器地址在运行时从 localStorage 读取（APK 分发场景必需）：
 *   用户在登录页输入 Jstart 服务器根地址（如 http://192.168.1.100:8080），
 *   保存后自动拼接 /webui/api
 * - 未配置时回退：VITE_API_BASE 环境变量 > 相对路径 /webui/api（同源 Nginx 反向代理）
 * - 开发环境：通过 Vite 代理（/api → 远程后端 /webui/api）
 * - 错误提示使用 antd-mobile 的 Toast
 */

import axios from 'axios';
import type { AxiosRequestConfig } from 'axios';
import { Toast } from 'antd-mobile';

/** localStorage 中服务器地址的存储键 */
export const SERVER_URL_KEY = 'serverUrl';

/** 当前生效的 API 基地址（每次请求动态计算，支持运行时切换服务器） */
export function getApiBase(): string {
  const rootUrl = localStorage.getItem(SERVER_URL_KEY)?.trim();
  if (rootUrl && /^https?:\/\//i.test(rootUrl)) {
    return rootUrl.replace(/\/+$/, '') + '/webui/api';
  }
  return (
    import.meta.env.VITE_API_BASE ||
    (import.meta.env.PROD ? '/webui/api' : '/api')
  );
}

/** 保存服务器地址。地址变更后旧服务器的 token 已失效，一并清除。 */
export function saveServerUrl(url: string): void {
  const trimmed = url.trim();
  if (trimmed) {
    localStorage.setItem(SERVER_URL_KEY, trimmed);
  } else {
    localStorage.removeItem(SERVER_URL_KEY);
  }
  localStorage.removeItem('token');
}

const request = axios.create({
  // 全局超时兜底：后端挂起时避免 loading 永不结束（测试类接口后端另有自己的超时）
  timeout: 15000,
});

// 请求拦截器：动态注入 baseURL + Token
request.interceptors.request.use(config => {
  config.baseURL = getApiBase();
  const token = localStorage.getItem('token');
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
  error => {
    const status = error.response?.status;

    if (status === 401) {
      const url: string = error.config?.url || '';
      // 登录接口的 401 是业务失败（密码错误/账号无效/锁定），由调用方处理，
      // 不触发"登录过期"全局提示与跳转
      if (!url.includes('/auth/login')) {
        // Token 过期/无效 → 清除登录态并重定向
        localStorage.removeItem('token');
        Toast.show('登录已过期，请重新登录');
        // 延迟跳转前再次确认：若用户在窗口期内已重新登录，则不再强制跳转
        setTimeout(() => {
          if (!localStorage.getItem('token')) {
            window.location.href = '/login';
          }
        }, 800);
      }
    } else if (status === 429) {
      Toast.show('请求过于频繁，请稍后重试');
    } else if (status === 413) {
      Toast.show('请求内容过大，请减小文件大小后重试');
    } else if (status === 502) {
      Toast.show('后端服务暂时不可用（502 Bad Gateway）');
    } else if (status === 504) {
      Toast.show('请求超时（504 Gateway Timeout）');
    }

    return Promise.reject(error);
  }
);

interface TypedAxiosInstance {
  get<T = any>(url: string, config?: AxiosRequestConfig): Promise<T>;
  post<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T>;
  put<T = any>(url: string, data?: any, config?: AxiosRequestConfig): Promise<T>;
  delete<T = any>(url: string, config?: AxiosRequestConfig): Promise<T>;
}

export default request as TypedAxiosInstance;
