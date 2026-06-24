// webui-frontend/src/services/connectionTest.ts
/**
 * 连接测试接口封装。
 *
 * 提供 LLM / Embedding / Rerank / 代理 / 百度服务等外部依赖的连通性测试接口。
 * 所有接口返回延迟、状态码等诊断数据，用于快速定位服务异常。
 */
import request from '../utils/request';

/**
 * LLM 连通性测试。
 * @param params - 可选测试参数
 * @param params.model - 目标模型名称（默认使用配置中的 LLM_MODEL）
 * @param params.prompt - 测试提示词
 * @param params.max_tokens - 最大生成 token 数
 * @returns 模型名称、响应文本、延迟(ms)及用量统计
 */
export const testLLM = (params?: {
  model?: string;
  prompt?: string;
  max_tokens?: number;
}) =>
  request.post<{
    model: string;
    response: string;
    latency_ms: number;
    tokens: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
  }>('/config/test-llm', params || {});

/**
 * 嵌入模型连通性测试。
 * @param params - 可选测试参数
 * @param params.model - 嵌入模型名称
 * @param params.text - 测试文本
 * @returns 模型名、向量维度、延迟(ms)及向量样例
 */
export const testEmbedding = (params?: {
  model?: string;
  text?: string;
}) =>
  request.post<{
    model: string;
    dimensions: number;
    latency_ms: number;
    sample: number[];
  }>('/config/test-embedding', params || {});

/**
 * 重排序模型连通性测试。
 * @param params - 测试参数
 * @param params.model - 重排序模型名称
 * @param params.query - 查询文本
 * @param params.documents - 待排序文档列表（默认使用内置示例）
 * @returns 模型名、延迟(ms)、各文档相关度评分
 */
export const testRerank = (params: {
  model?: string;
  query: string;
  documents?: string[];
}) =>
  request.post<{
    model: string;
    latency_ms: number;
    results: { index: number; relevance_score: number }[];
  }>('/config/test-rerank', params);

/**
 * 通用 HTTP 代理连通性测试。
 * @param params - 测试参数
 * @param params.method - HTTP 方法（GET / POST）
 * @param params.url - 目标 URL
 * @param params.headers - 自定义请求头
 * @param params.body - 请求体（对象/字符串）
 * @param params.timeout - 超时时间(ms)
 * @param params.encoding - 编码模式（json / form / raw）
 * @returns 状态码、响应头、响应体及延迟(ms)
 */
export const proxyTest = (params: {
  method: 'GET' | 'POST';
  url: string;
  headers?: Record<string, string>;
  body?: any;
  timeout?: number;
  encoding?: 'json' | 'form' | 'raw';
}) =>
  request.post<{
    status_code: number;
    headers: Record<string, string>;
    body: string;
    latency_ms: number;
  }>('/config/proxy-test', params);

/**
 * 获取百度云 Access Token（用于 OCR / 审核等服务的认证）。
 * @returns Token 字符串、有效期、权限范围及来源（新获取/缓存）
 */
export const getBaiduToken = () =>
  request.post<{
    access_token: string;
    expires_in: number;
    scope: string;
    source: 'fresh' | 'cache';
  }>('/config/baidu-token');