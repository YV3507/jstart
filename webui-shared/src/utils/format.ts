// webui-frontend/src/utils/format.ts
/**
 * 通用格式化工具函数集。
 *
 * 集中管理时间、数字、文本等格式化逻辑，避免各页面重复实现。
 * 所有函数的输入/输出统一，方便测试和复用。
 */

/**
 * 将秒数格式化为"X天 X小时 X分钟"的中文可读字符串。
 * @param seconds - 秒数（允许 null 或 undefined）
 * @returns 格式化后的字符串，无效输入返回"未知"
 * @example formatUptime(90061) => "1天 1小时 1分钟"
 */
export function formatUptime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '未知';
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return `${days}天 ${hours}小时 ${minutes}分钟`;
}