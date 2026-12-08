// webui-mobile/src/native/upload.ts
/**
 * 原生 multipart 上传辅助。
 *
 * 背景：直接 CapacitorHttp.request({ data: FormData }) 在原生桥里对 FormData
 * 的序列化并不可靠；这里把文件读成 base64，交给 JstartHttp 的 multipart 编码器，
 * 保证表情包上传在 APK 内可用。
 */

import { getApiBase } from '@shared/utils/request';
import { getToken } from '../auth/tokenStore';
import { httpRequest } from './index';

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

export async function uploadMemeNative(file: File, tags: string): Promise<void> {
  const base = getApiBase();
  if (!/^https?:\/\//i.test(base)) {
    throw new Error('请先在登录页配置服务器地址');
  }

  const token = await getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;

  const base64 = await fileToBase64(file);
  const response = await httpRequest({
    url: `${base}/meme/upload`,
    method: 'POST',
    headers,
    parts: [
      {
        name: 'file',
        fileName: file.name || 'meme.png',
        mime: file.type || 'application/octet-stream',
        base64,
      },
      { name: 'tags', value: tags },
    ],
    timeoutMs: 30000,
  });

  if (response.status < 200 || response.status >= 300) {
    let detail = '上传失败';
    if (typeof response.data === 'string') {
      try {
        const parsed = JSON.parse(response.data) as { detail?: string };
        if (parsed.detail) detail = parsed.detail;
      } catch {
        if (response.data) detail = response.data;
      }
    }
    throw new Error(detail);
  }
}
