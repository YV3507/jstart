// webui-frontend/src/utils/stringify.ts
/**
 *  JSON 格式化与校验工具（从结果卡片中提取复用）
 */

/**
 * 尝试将 JSON 字符串格式化，失败则返回原始字符串
 */
export const formatJsonBody = (body: string): string => {
  try {
    const obj = JSON.parse(body);
    return JSON.stringify(obj, null, 2);
  } catch {
    return body;
  }
};

/**
 * 判断字符串是否为合法 JSON
 */
export const isValidJson = (body: string): boolean => {
  try {
    JSON.parse(body);
    return true;
  } catch {
    return false;
  }
};