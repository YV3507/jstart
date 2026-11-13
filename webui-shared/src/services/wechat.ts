// webui-frontend/src/services/wechat.ts
/**
 * 微信桥接管理 API 封装。
 *
 * 提供微信适配器的状态查询、二维码获取、断开/重连/重新登录等操作接口，
 * 以及 FakeQQ 映射计算工具。
 */

import request from '../utils/request';

/** 微信桥接运行状态 */
export interface WeChatStatus {
  enabled: boolean;
  logged_in: boolean;
  bot_online: boolean;
  heartbeat_alive: boolean;
  heartbeat_task_running: boolean;
  heartbeat_interval: number;
  user_count: number;
  active_users: number;
  expired_users: number;
  passive_users: number;
  bot_fake_qq: number;
  /** 机器人自身的命名空间 ID（如 wechat:bot） */
  self_id: string;
  degrade_mode: 'normal' | 'text_only';
  rate_limit: number;
  allow_users: string | null;
  cred_path: string;
  cred_exists: boolean;
  login_error: string | null;
  message_count: number;
  last_message_ago: number;
  start_completed: boolean;
  callback_registered: boolean;
  callback_success_count: number;
  callback_error_count: number;
  callback_last_error: string | null;
  whitelist_blocked: number;
  ratelimit_blocked: number;
  known_users: { wx_user_id: string; user_id?: string; fake_qq: number }[];
}

/** 微信操作响应 */
export interface WeChatActionResponse {
  success?: boolean;
  message: string;
  logged_in: boolean;
  qr_available?: boolean;
  qr_url?: string | null;
  qr_text?: string | null;
  cred_path?: string | null;
  cred_deleted?: boolean;
  login_error?: string | null;
}

/** 二维码响应 */
export interface QrCodeResponse {
  logged_in: boolean;
  qr_available: boolean;
  qr_url: string;
  qr_text: string;
}

export const getWeChatStatus = () => request.get<WeChatStatus>('/wechat/status');

export const getWeChatQrcode = () => request.get<QrCodeResponse>('/wechat/qrcode');

export const disconnectWeChat = () => request.post<WeChatActionResponse>('/wechat/disconnect');

export const reconnectWeChat = () => request.post<WeChatActionResponse>('/wechat/reconnect');

export const reloginWeChat = () => request.post<WeChatActionResponse>('/wechat/relogin');

export interface CalcFakeQqResponse {
  wx_user_id: string;
  qq_base: number;
  fake_qq: number;
  algorithm: string;
}

export const calcFakeQq = (wx_user_id: string, qq_base?: number) =>
  request.post<CalcFakeQqResponse>('/wechat/calc-fake-qq', null, {
    params: { wx_user_id, ...(qq_base !== undefined ? { qq_base } : {}) },
  });
