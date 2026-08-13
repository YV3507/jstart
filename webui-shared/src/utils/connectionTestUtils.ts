// webui-shared/src/utils/connectionTestUtils.ts
/**
 * 连接测试页面的工具函数（与 UI 库无关的纯逻辑部分）。
 *
 * 桌面端（webui-frontend）与移动端（webui-mobile）共用；
 * 需要用户提示的函数（formatJsonField）通过 onError 回调注入，
 * 由各端传入 antd message / antd-mobile Toast。
 */

/**
 * 格式化 JSON 字段（用于请求头 / 请求体输入框）。
 * 解析失败时调用 onError 提示，由调用方决定展示方式。
 */
export const formatJsonField = (
  form: any,
  fieldName: string,
  onError: (msg: string) => void,
) => {
  const raw = form.getFieldValue(fieldName) || '';
  try {
    const obj = JSON.parse(raw);
    form.setFieldsValue({ [fieldName]: JSON.stringify(obj, null, 2) });
  } catch {
    onError(`${fieldName === 'headers' ? '请求头' : '请求体'} JSON 格式无效`);
  }
};

/**
 * 智能解析请求体：若以 { 或 [ 开头则尝试 JSON 解析，否则返回原字符串
 */
export const parseRequestBody = (raw: string): any => {
  if (/^\s*[{\[]/.test(raw)) {
    return JSON.parse(raw); // 可能抛出异常
  }
  return raw;
};

/**
 * 解析请求头 JSON 字符串
 */
export const parseHeaders = (raw: string): Record<string, string> | undefined => {
  if (!raw) return undefined;
  return JSON.parse(raw); // 可能抛出异常
};

/**
 * 将 File 对象转换为 Base64 字符串（去掉 data:image/...;base64, 前缀）
 * 百度 OCR 要求纯 base64 编码，需去掉编码头
 */
export const fileToBase64 = (file: File): Promise<string> => {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = reader.result as string;
      // 去掉 data:image/jpeg;base64, 前缀，保留纯 base64 字符串
      const base64 = dataUrl.split(',')[1] || dataUrl;
      resolve(base64);
    };
    reader.onerror = () => reject(new Error('图片读取失败'));
    reader.readAsDataURL(file);
  });
};

/**
 * 将 File 对象转换为 data URL（用于图片预览）
 */
export const fileToDataUrl = (file: File): Promise<string> => {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(new Error('图片读取失败'));
    reader.readAsDataURL(file);
  });
};
