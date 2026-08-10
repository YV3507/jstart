// webui-frontend/src/utils/logParser.ts
/**
 * 日志解析工具：将原始日志字符串转换为结构化对象
 * 统一解析逻辑，避免在页面中重复定义
 */

/** 单条日志的结构化表示 */
export interface LogEntry {
  key: number;
  time: string;
  level: string;
  source: string;
  body: string;
  raw: string;
  parseError?: boolean;
}

/**
 * 解析单行日志
 * 预期格式：`MM-DD HH:mm:ss [LEVEL] source body`
 * @param line 原始日志字符串
 * @param index 用于列表 key 的索引
 * @returns 解析后的 LogEntry 对象
 */
export const parseLogLine = (line: string, index: number): LogEntry => {
  const pattern = /^(\d{2}-\d{2}\s\d{2}:\d{2}:\d{2})\s+\[([A-Z]+)\]\s+(\S+)\s+(.*)$/;
  const match = line.match(pattern);
  if (match) {
    let body = match[4].trimStart();
    if (body.startsWith('| ')) body = body.slice(2);
    return {
      key: index,
      time: match[1],
      level: match[2],
      source: match[3],
      body,
      raw: line,
      parseError: false,
    };
  }
  // 格式不匹配时，整个行放入 body，标记为无法解析
  return {
    key: index,
    time: '',
    level: 'UNKNOWN',
    source: '',
    body: line,
    raw: line,
    parseError: true,
  };
};