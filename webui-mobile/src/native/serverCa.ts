// webui-mobile/src/native/serverCa.ts
/**
 * 自签 HTTPS 的可选 CA 配置（仅保存在本机，不上传服务器）。
 *
 * Axios adapter 在每次请求时读取该值，通过 JstartHttp 的 caPem 参数传入；
 * 未配置时使用系统信任链。
 */

export const SERVER_CA_KEY = 'jstart.serverCaPem';

export function getServerCaPem(): string | null {
  const value = localStorage.getItem(SERVER_CA_KEY);
  const trimmed = value?.trim();
  return trimmed ? trimmed : null;
}

export function setServerCaPem(pem: string): void {
  localStorage.setItem(SERVER_CA_KEY, pem.trim());
}

export function clearServerCaPem(): void {
  localStorage.removeItem(SERVER_CA_KEY);
}

/** 基础 PEM 形态校验；证书本身是否有效由 Java 侧 CertificateFactory 决定。 */
export function isValidCaPem(pem: string): boolean {
  const text = pem.trim();
  const blocks = text.match(/-----BEGIN CERTIFICATE-----[\s\S]*?-----END CERTIFICATE-----/g);
  if (!blocks || blocks.length === 0) return false;
  return blocks.every((block) => {
    const base64 = block
      .replace(/-----BEGIN CERTIFICATE-----/g, '')
      .replace(/-----END CERTIFICATE-----/g, '')
      .replace(/\s+/g, '');
    if (base64.length < 64) return false;
    try {
      const der = atob(base64);
      // X.509 DER 以 SEQUENCE (0x30) 开头
      return der.length > 0 && der.charCodeAt(0) === 0x30;
    } catch {
      return false;
    }
  });
}
