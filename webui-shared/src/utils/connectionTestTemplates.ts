// webui-shared/src/utils/connectionTestTemplates.ts
/**
 * 连接测试页面的代理测试模板和百度服务测试模板。
 *
 * 提供通用的 HTTP 测试预设模板，用户可直接选择使用，
 * 减少手动填写 URL、请求头、请求体的工作量。
 * 桌面端（webui-frontend）与移动端（webui-mobile）共用。
 */

// 通用代理及百度服务模板
export interface ProxyTemplate {
  label: string;
  desc: string;
  method: 'GET' | 'POST';
  url: string;
  headers: Record<string, string>;
  body: any;                     // 可以是对象或字符串（raw 时）
  encoding?: 'json' | 'form' | 'raw';  // 编码模式
}

export const GENERAL_PROXY_TEMPLATES: ProxyTemplate[] = [
  // 移除阿里云 IQS 模板，仅保留自定义 Chat Completions
  {
    label: '自定义 Chat Completions',
    desc: '使用 {LLM_API_KEY} 占位符，测试任意 OpenAI 兼容接口',
    method: 'POST',
    url: 'https://api.deepseek.com/v1/chat/completions',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': 'Bearer {LLM_API_KEY}',
    },
    body: {
      model: 'deepseek-chat',
      messages: [{ role: 'user', content: 'Hello' }],
      max_tokens: 100,
    },
    encoding: 'json',
  },
];

export const BAIDU_TEMPLATES: ProxyTemplate[] = [
  {
    label: '通用文字识别（OCR）',
    desc: '需有效 access_token，图片 base64 填于 image 字段',
    method: 'POST',
    url: 'https://aip.baidubce.com/rest/2.0/ocr/v1/general_basic?access_token=YOUR_ACCESS_TOKEN',
    headers: {},  // Content-Type 由 encoding 自动设置
    body: {
      image: '<base64 图片数据>',
      language_type: 'CHN_ENG',
      detect_direction: 'true',
    },
    encoding: 'form',
  },
  {
    label: '内容审核（文本 V2）',
    desc: '需有效 access_token，审核文本填入 text 字段',
    method: 'POST',
    url: 'https://aip.baidubce.com/rest/2.0/solution/v1/text_censor/v2/user_defined?access_token=YOUR_ACCESS_TOKEN',
    headers: {},
    body: {
      text: '测试文本',
    },
    encoding: 'form',
  },
];
