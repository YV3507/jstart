// webui-frontend/src/services/auth.ts
/**
 * 认证接口封装。
 *
 * 提供管理员登录接口，后端校验 QQ 号（及可选密码）后返回 JWT Token。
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
 * 管理员登录。
 * @param user_id - 管理员 QQ 号
 * @param password - 可选密码（WebUI 配置了 WEBUI_PASSWORD 时需要）
 * @returns JWT access_token 及 token 类型
 */
export const login = (user_id: number, password?: string) => {
  return request.post<LoginResponse>('/auth/login', { user_id, password });
};