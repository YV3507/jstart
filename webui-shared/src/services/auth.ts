// webui-shared/src/services/auth.ts
/**
 * 认证接口封装。
 *
 * 提供 WebUI 账号登录接口：后端校验配置的账号与密码后返回 JWT Token。
 * Token 由前端存储在 localStorage 中，后续请求通过 Axios 拦截器自动携带。
 *
 * 认证流程：
 *   login() → 后端校验 → 返回 JWT → 前端存入 localStorage → 请求拦截器注入 Authorization header
 */
import request from '../utils/request';

interface LoginResponse {
  access_token: string;
  token_type: string;
}

/**
 * WebUI 登录。
 * @param username - WebUI 登录账号（WEBUI_USERNAME，与平台账号无关）
 * @param password - WebUI 登录密码（WEBUI_PASSWORD）
 * @returns JWT access_token 及 token 类型
 */
export const login = (username: string, password?: string) => {
  return request.post<LoginResponse>('/auth/login', { username, password });
};
