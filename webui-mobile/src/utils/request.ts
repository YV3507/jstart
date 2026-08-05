// webui-mobile/src/utils/request.ts
/**
 * Axios 实例与拦截器（移动端版）
 * - 开发环境：通过 Vite 代理（/api → 远程后端 /webui/api）
 * - 生产环境：优先使用 VITE_API_BASE 环境变量指定的绝对地址，
 *   否则回退到相对路径 /webui/api（同源 Nginx 反向代理）
 * - 错误提示使用 antd-mobile 的 Toast
 */

import axios from 'axios';
import type { AxiosRequestConfig } from 'axios';
import { Toast } from 'antd-mobile';

const baseURL =
  import.meta.env.VITE_API_BASE ||
  (import.meta.env.PROD ? '/webui/api' : '/api');

const request = axios.create({ baseURL });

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
    return response.data;
  },
  error => {
    const status = error.response?.status;

    if (status === 401) {
      // Token 过期/无效 → 清除登录态并重定向
      localStorage.removeItem('token');
      Toast.show('登录已过期，请重新登录');
      setTimeout(() => { window.location.href = '/login'; }, 800);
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
