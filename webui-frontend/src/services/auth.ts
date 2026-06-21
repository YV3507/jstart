// src/services/auth.ts
// 认证接口封装
// - 使用 request 实例（自动携带 token）
// - 直接通过泛型指定返回类型，无需手动断言

import request from '../utils/request';

interface LoginResponse {
  access_token: string;
  token_type: string;
}

/**
 * 管理员登录
 * @param user_id QQ号
 * @param password 可选密码
 * @returns 包含 access_token 的登录响应
 */
export const login = (user_id: number, password?: string) => {
  return request.post<LoginResponse>('/auth/login', { user_id, password });
};