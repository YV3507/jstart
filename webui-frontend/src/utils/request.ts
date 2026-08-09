// webui-frontend/src/utils/request.ts
/**
 * Axios 实例与拦截器（修正版）
 * - 使用类型断言让 get/post 等方法返回正确的泛型 Promise
 * - 保持拦截器原有的解包逻辑，不做二次包装
 * - 服务层可以直接使用 request.get<MyType>(...) 获得正确类型
 */

import axios from 'axios';
import type { AxiosRequestConfig } from 'axios';
import { message } from 'antd';

// ✅ 开发环境：通过 Vite 代理（/api → 远程后端 /webui/api）
// ✅ 生产环境：直接请求相对路径 /webui/api，由 Nginx 反向代理
const baseURL = import.meta.env.PROD
  ? '/webui/api'               // 生产环境 Nginx 代理
  : '/api';                    // 开发环境 Vite 代理

const request = axios.create({
  baseURL,
  // 全局超时兜底：后端挂起时避免 loading 永不结束（测试类接口后端另有自己的超时）
  timeout: 15000,
});

// 请求拦截器：自动注入 Token
request.interceptors.request.use(config => {
  const token = localStorage.getItem('token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// 响应拦截器：成功时直接返回 response.data，失败时处理各类错误状态码
request.interceptors.response.use(
  (response) => {
    // 这里实际返回的是后端 JSON 数据（如 SystemStatus, MemeListResponse 等）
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
        message.error('登录已过期，请重新登录');
        // 延迟跳转前再次确认：若用户在窗口期内已重新登录，则不再强制跳转
        setTimeout(() => {
          if (!localStorage.getItem('token')) {
            window.location.href = '/login';
          }
        }, 800);
      }
    } else if (status === 429) {
      // 后端全局限流触发
      message.warning('请求过于频繁，请稍后重试');
    } else if (status === 413) {
      message.error('请求内容过大，请减小文件大小后重试');
    } else if (status === 502) {
      message.error('后端服务暂时不可用（502 Bad Gateway）');
    } else if (status === 504) {
      message.error('请求超时（504 Gateway Timeout）');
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