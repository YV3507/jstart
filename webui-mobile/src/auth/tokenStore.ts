// webui-mobile/src/auth/tokenStore.ts
/**
 * 移动端 token 存储：APK 内走 Android Keystore（JstartSecureStore），Web/开发环境走 localStorage。
 *
 * - 内存缓存避免每个请求都做一次 Keystore 解密。
 * - 懒迁移：老版本只把 token 放在 localStorage；首次读取时迁移到安全存储并删除 legacy。
 * - 安全存储异常时回退 localStorage，保证登录不被硬阻断（会失去加密收益）。
 */

import { isNativePlatform, secureStoreGet, secureStoreRemove, secureStoreSet } from '../native';

const TOKEN_KEY = 'token';
const NATIVE_STORE_KEY = 'token';

/** undefined = 尚未读取；null = 已读取且无 token */
let cached: string | null | undefined;

/** 解码 JWT payload 检查是否过期 */
export function isTokenExpired(token: string): boolean {
  try {
    const payloadBase64 = token.split('.')[1];
    if (!payloadBase64) return true;
    const payload = JSON.parse(atob(payloadBase64));
    return payload.exp * 1000 < Date.now();
  } catch {
    return true;
  }
}

export async function getToken(): Promise<string | null> {
  if (cached !== undefined) return cached;

  if (!isNativePlatform()) {
    cached = localStorage.getItem(TOKEN_KEY);
    return cached;
  }

  try {
    let token = await secureStoreGet(NATIVE_STORE_KEY);
    if (!token) {
      const legacy = localStorage.getItem(TOKEN_KEY);
      if (legacy) {
        await secureStoreSet(NATIVE_STORE_KEY, legacy);
        token = legacy;
      }
    }
    // 无论是否迁移成功，都清掉 WebView 里的旧 token
    localStorage.removeItem(TOKEN_KEY);
    cached = token;
    return cached;
  } catch {
    // Keystore 异常/密钥失效：退回 localStorage，避免用户无法登录
    cached = localStorage.getItem(TOKEN_KEY);
    return cached;
  }
}

export async function saveToken(token: string): Promise<void> {
  cached = token;
  if (!isNativePlatform()) {
    localStorage.setItem(TOKEN_KEY, token);
    return;
  }
  try {
    await secureStoreSet(NATIVE_STORE_KEY, token);
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    // 安全存储不可用时保底：至少保证本次登录可用
    localStorage.setItem(TOKEN_KEY, token);
  }
}

export async function clearToken(): Promise<void> {
  cached = null;
  localStorage.removeItem(TOKEN_KEY);
  if (!isNativePlatform()) return;
  try {
    await secureStoreRemove(NATIVE_STORE_KEY);
  } catch {
    // 清除失败不阻断登出；下次 getToken 会重新尝试迁移/读取
  }
}

/** 供测试/调试显式丢弃内存缓存 */
export function resetTokenCache(): void {
  cached = undefined;
}
