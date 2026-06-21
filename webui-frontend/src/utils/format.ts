// src/utils/format.ts
// 通用格式化工具：时间、数字、文本等

/**
 * 将秒数格式化为“X天 X小时 X分钟”的可读字符串
 * @param seconds 秒数
 * @returns 格式化后的字符串，无效输入返回“未知”
 */
export function formatUptime(seconds: number | null | undefined): string {
  if (!seconds && seconds !== 0) return '未知';
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return `${days}天 ${hours}小时 ${minutes}分钟`;
}

// 可在此扩展其他格式化函数，如 formatNumber、formatDate 等