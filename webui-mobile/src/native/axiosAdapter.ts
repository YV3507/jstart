// webui-mobile/src/native/axiosAdapter.ts
/**
 * Axios 原生适配器：把 APK 内的业务请求统一交给 JstartHttp（Java）。
 *
 * 相比原 CapacitorHttp 适配器：
 *  - 补上非 2xx 的 reject（原适配器不调用 settle，401/429 拦截器可能不触发）
 *  - 支持 multipart（FormData → parts）、blob/arraybuffer 响应、按请求 CA
 *  - 与 JstartHttp 的 Java 实现共享超时/错误语义
 */

import { AxiosError } from 'axios';
import type { AxiosResponse, InternalAxiosRequestConfig } from 'axios';
import { httpRequest, type NativeHttpResponse, type NativeMultipartPart } from './index';
import { getServerCaPem } from './serverCa';

function normalizeHeaders(headers: unknown): Record<string, string> {
  const result: Record<string, string> = {};
  if (!headers) return result;
  const h = headers as {
    toJSON?: () => Record<string, unknown>;
    forEach?: (cb: (value: unknown, key: string) => void) => void;
  };
  if (typeof h.toJSON === 'function') {
    for (const [key, value] of Object.entries(h.toJSON())) {
      if (value != null) result[key] = String(value);
    }
    return result;
  }
  if (typeof h.forEach === 'function') {
    h.forEach((value, key) => {
      if (value != null) result[key] = String(value);
    });
    return result;
  }
  for (const [key, value] of Object.entries(headers as Record<string, unknown>)) {
    if (value != null) result[key] = String(value);
  }
  return result;
}

function appendParams(url: string, params: unknown): string {
  if (!params || typeof params !== 'object') return url;
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params as Record<string, unknown>)) {
    if (value == null) continue;
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item != null) search.append(key, String(item));
      }
    } else {
      search.append(key, String(value));
    }
  }
  const query = search.toString();
  if (!query) return url;
  return `${url}${url.includes('?') ? '&' : '?'}${query}`;
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || '');
      resolve(result.includes(',') ? result.split(',')[1] : result);
    };
    reader.onerror = () => reject(reader.error ?? new Error('读取文件失败'));
    reader.readAsDataURL(file);
  });
}

function bufferToBase64(buffer: ArrayBuffer): string {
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

async function formDataToParts(form: FormData): Promise<NativeMultipartPart[]> {
  const parts: NativeMultipartPart[] = [];
  const pending: Promise<void>[] = [];
  form.forEach((value, name) => {
    if (typeof value === 'string') {
      parts.push({ name, value });
      return;
    }
    const file = value as File;
    pending.push(
      fileToBase64(file).then((base64) => {
        parts.push({
          name,
          fileName: file.name || 'file',
          mime: file.type || 'application/octet-stream',
          base64,
        });
      }),
    );
  });
  await Promise.all(pending);
  return parts;
}

async function buildBody(config: InternalAxiosRequestConfig): Promise<{
  body?: string;
  bodyBase64?: string;
  parts?: NativeMultipartPart[];
  contentType?: string;
}> {
  const data = config.data;
  if (data == null) return {};

  if (typeof FormData !== 'undefined' && data instanceof FormData) {
    return { parts: await formDataToParts(data) };
  }
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    return {
      bodyBase64: bufferToBase64(await data.arrayBuffer()),
      contentType: data.type || undefined,
    };
  }
  if (data instanceof ArrayBuffer) {
    return { bodyBase64: bufferToBase64(data) };
  }
  if (typeof data === 'string') {
    return { body: data };
  }
  return { body: JSON.stringify(data), contentType: 'application/json' };
}

function getHeader(headers: Record<string, string>, name: string): string | undefined {
  const target = name.toLowerCase();
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === target) return value;
  }
  return undefined;
}

function decodeResponseData(
  response: NativeHttpResponse,
  responseType: string | undefined,
  headers: Record<string, string>,
): unknown {
  const contentType = getHeader(headers, 'content-type') || '';
  const raw = response.data;

  if (responseType === 'blob') {
    const buffer = base64ToBuffer(String(raw ?? ''));
    return new Blob([buffer], { type: contentType || 'application/octet-stream' });
  }
  if (responseType === 'arraybuffer') {
    return base64ToBuffer(String(raw ?? ''));
  }
  if (typeof raw !== 'string') return raw;

  if (contentType.toLowerCase().includes('application/json') && raw.length > 0) {
    try {
      return JSON.parse(raw);
    } catch {
      return raw;
    }
  }
  return raw;
}

/** 创建 APK 内使用的 Axios 适配器。 */
export function createNativeHttpAdapter() {
  return async (config: InternalAxiosRequestConfig): Promise<AxiosResponse> => {
    const base = config.baseURL || '';
    const rawUrl = config.url || '';
    const fullUrl = /^https?:\/\//i.test(rawUrl) ? rawUrl : `${base}${rawUrl}`;
    if (!/^https?:\/\//i.test(fullUrl)) {
      throw new AxiosError(`无效的请求地址: ${fullUrl}`, AxiosError.ERR_INVALID_URL, config);
    }

    const headers = normalizeHeaders(config.headers);
    const body = await buildBody(config);
    const hasContentType = Object.keys(headers).some((key) => key.toLowerCase() === 'content-type');
    if (body.contentType && !hasContentType) headers['Content-Type'] = body.contentType;

    let response: NativeHttpResponse;
    try {
      response = await httpRequest({
        url: appendParams(fullUrl, config.params),
        method: (config.method || 'get').toUpperCase(),
        headers,
        body: body.body,
        bodyBase64: body.bodyBase64,
        parts: body.parts,
        responseType:
          config.responseType === 'json'
            ? 'json'
            : config.responseType === 'blob' || config.responseType === 'arraybuffer'
              ? 'blob'
              : 'text',
        timeoutMs: config.timeout,
        caPem: getServerCaPem() || undefined,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : '网络请求失败';
      throw new AxiosError(message, AxiosError.ERR_NETWORK, config, {});
    }

    const responseHeaders = response.headers || {};
    const data = decodeResponseData(response, config.responseType, responseHeaders);
    const axiosResponse: AxiosResponse = {
      data,
      status: response.status,
      statusText: '',
      headers: responseHeaders,
      config,
      request: {},
    };

    const validateStatus = config.validateStatus ?? ((status: number) => status >= 200 && status < 300);
    if (!validateStatus(response.status)) {
      throw new AxiosError(
        `Request failed with status code ${response.status}`,
        response.status >= 400 && response.status < 500
          ? AxiosError.ERR_BAD_REQUEST
          : AxiosError.ERR_BAD_RESPONSE,
        config,
        {},
        axiosResponse,
      );
    }

    return axiosResponse;
  };
}
