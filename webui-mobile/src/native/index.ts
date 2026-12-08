// webui-mobile/src/native/index.ts
/**
 * Java 平台能力桥（方案 A）。
 *
 * 设计约束：
 *  - 只暴露“平台能力”，不承载业务规则/UI；业务仍在 TS 层。
 *  - 所有方法都有 Web fallback，保证 `npm run dev` 与桌面浏览器可用。
 *  - 原生插件由 `JstartNativePlugin` 实现（android/.../plugins/）。
 */

import { Capacitor, registerPlugin } from '@capacitor/core';

/** 桥接契约版本：Java/TS 两侧同时递增，避免静默不兼容 */
export const NATIVE_API_VERSION = 1;

export interface NativeInfo {
  apiVersion: number;
  versionName: string;
  versionCode: number;
  packageName: string;
}

export interface NativeScanResult {
  text: string;
}

export interface NativeDownloadResult {
  id: number;
  status: 'enqueued' | 'external';
}

export interface JstartNativePlugin {
  getInfo(): Promise<NativeInfo>;
  scanQr(): Promise<NativeScanResult>;
  openExternal(options: { url: string }): Promise<void>;
  downloadAndInstall(options: {
    url: string;
    fileName?: string;
  }): Promise<NativeDownloadResult>;
}

export interface NativeMultipartPart {
  name: string;
  /** 普通字段值；与 base64 二选一 */
  value?: string;
  /** 文件内容的 base64（不含 data: 前缀）；与 value 二选一 */
  base64?: string;
  fileName?: string;
  mime?: string;
}

export interface NativeHttpRequest {
  url: string;
  method?: string;
  headers?: Record<string, string>;
  /** 文本/JSON 请求体（字符串） */
  body?: string;
  /** 二进制请求体（base64） */
  bodyBase64?: string;
  /** multipart parts；存在时优先于 body/bodyBase64 */
  parts?: NativeMultipartPart[];
  contentType?: string;
  responseType?: 'json' | 'text' | 'blob';
  timeoutMs?: number;
  /** PEM 格式 CA；仅对该请求生效，用于自签 HTTPS */
  caPem?: string;
}

export interface NativeHttpResponse {
  status: number;
  headers: Record<string, string>;
  /** responseType=blob 时为 base64 字符串，否则为文本 */
  data: any;
  base64?: boolean;
}

export interface JstartHttpPlugin {
  request(options: NativeHttpRequest): Promise<NativeHttpResponse>;
}

export interface JstartSecureStorePlugin {
  set(options: { key: string; value: string }): Promise<void>;
  get(options: { key: string }): Promise<{ value: string | null }>;
  remove(options: { key: string }): Promise<void>;
  clear(): Promise<void>;
}

const JstartNative = registerPlugin<JstartNativePlugin>('JstartNative');
const JstartHttp = registerPlugin<JstartHttpPlugin>('JstartHttp');
const JstartSecureStore = registerPlugin<JstartSecureStorePlugin>('JstartSecureStore');

/** 当前是否运行在 APK（原生）环境 */
export function isNativePlatform(): boolean {
  return Capacitor.isNativePlatform();
}

/** 原生版本信息；Web 环境返回构建期版本，apiVersion=0 表示无原生桥 */
export async function getNativeInfo(): Promise<NativeInfo> {
  if (!isNativePlatform()) {
    return {
      apiVersion: 0,
      versionName: __APP_VERSION__,
      versionCode: 0,
      packageName: 'web',
    };
  }
  const info = await JstartNative.getInfo();
  if (info.apiVersion !== NATIVE_API_VERSION) {
    console.warn(
      `[JstartNative] bridge version mismatch: java=${info.apiVersion}, ts=${NATIVE_API_VERSION}`,
    );
  }
  return info;
}

/** 原生扫码；Web 环境抛错，由调用方回退到 getUserMedia + jsQR */
export async function scanQr(): Promise<NativeScanResult> {
  if (!isNativePlatform()) {
    throw Object.assign(new Error('native scanner unavailable'), {
      code: 'E_UNAVAILABLE',
    });
  }
  return JstartNative.scanQr();
}

/** 用系统浏览器打开外部 URL（下载页、帮助链接等） */
export async function openExternal(url: string): Promise<void> {
  if (!/^https?:\/\//i.test(url)) {
    throw new Error('仅允许 http/https URL');
  }
  if (!isNativePlatform()) {
    window.open(url, '_blank', 'noopener,noreferrer');
    return;
  }
  await JstartNative.openExternal({ url });
}

/**
 * 下载并安装 APK。
 * Web 环境退化为新标签页打开下载地址；原生环境走 DownloadManager + FileProvider。
 */
export async function downloadAndInstall(
  url: string,
  fileName?: string,
): Promise<NativeDownloadResult> {
  if (!/^https?:\/\//i.test(url)) {
    throw new Error('仅允许 http/https URL');
  }
  if (!isNativePlatform()) {
    window.open(url, '_blank', 'noopener,noreferrer');
    return { id: 0, status: 'external' };
  }
  return JstartNative.downloadAndInstall({ url, fileName });
}

/**
 * 原生 HTTP：JSON / 文本 / 二进制 / multipart，支持按请求指定 CA。
 * Web 环境用 fetch 兜底（受同源/CORS 限制，仅用于开发调试）。
 */
export async function httpRequest(
  options: NativeHttpRequest,
): Promise<NativeHttpResponse> {
  if (!/^https?:\/\//i.test(options.url)) {
    throw new Error('仅允许 http/https URL');
  }

  if (isNativePlatform()) {
    return JstartHttp.request(options);
  }

  const headers = new Headers(options.headers);
  if (options.contentType) headers.set('Content-Type', options.contentType);

  let body: BodyInit | undefined;
  if (options.parts && options.parts.length > 0) {
    const form = new FormData();
    for (const part of options.parts) {
      if (part.base64 != null) {
        const buffer = base64ToBuffer(part.base64);
        form.append(
          part.name,
          new Blob([buffer], { type: part.mime || 'application/octet-stream' }),
          part.fileName || 'file',
        );
      } else {
        form.append(part.name, part.value ?? '');
      }
    }
    // 让浏览器自动生成 multipart boundary
    headers.delete('Content-Type');
    body = form;
  } else if (options.bodyBase64) {
    body = base64ToBuffer(options.bodyBase64);
  } else if (options.body != null) {
    body = options.body;
  }

  const response = await fetch(options.url, {
    method: options.method || 'GET',
    headers,
    body,
  });
  const responseHeaders: Record<string, string> = {};
  response.headers.forEach((value, key) => {
    responseHeaders[key] = value;
  });

  let data: any;
  let base64 = false;
  if (options.responseType === 'blob') {
    const blob = await response.blob();
    data = arrayBufferToBase64(await blob.arrayBuffer());
    base64 = true;
  } else {
    data = await response.text();
  }

  return {
    status: response.status,
    headers: responseHeaders,
    data,
    base64,
  };
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}

function base64ToBuffer(base64: string): ArrayBuffer {
  const binary = atob(base64.includes('base64,') ? base64.split('base64,')[1] : base64);
  const buffer = new ArrayBuffer(binary.length);
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return buffer;
}

/** 安全存储：APK 内走 Android Keystore；Web 退化为 localStorage（仅开发用） */
export async function secureStoreSet(key: string, value: string): Promise<void> {
  if (isNativePlatform()) {
    await JstartSecureStore.set({ key, value });
    return;
  }
  localStorage.setItem(`jstart.secure.${key}`, value);
}

export async function secureStoreGet(key: string): Promise<string | null> {
  if (isNativePlatform()) {
    const result = await JstartSecureStore.get({ key });
    return result.value;
  }
  return localStorage.getItem(`jstart.secure.${key}`);
}

export async function secureStoreRemove(key: string): Promise<void> {
  if (isNativePlatform()) {
    await JstartSecureStore.remove({ key });
    return;
  }
  localStorage.removeItem(`jstart.secure.${key}`);
}

export async function secureStoreClear(): Promise<void> {
  if (isNativePlatform()) {
    await JstartSecureStore.clear();
    return;
  }
  for (let i = localStorage.length - 1; i >= 0; i--) {
    const key = localStorage.key(i);
    if (key?.startsWith('jstart.secure.')) localStorage.removeItem(key);
  }
}

