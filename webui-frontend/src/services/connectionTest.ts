// src/services/connectionTest.ts
// 模型与服务连通性测试 API
import request from '../utils/request';

/** LLM 测试 */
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

/** 嵌入模型测试 */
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

/** 重排序模型测试 */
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

/** 通用代理测试（新增 encoding 参数） */
export const proxyTest = (params: {
  method: 'GET' | 'POST';
  url: string;
  headers?: Record<string, string>;
  body?: any;
  timeout?: number;
  encoding?: 'json' | 'form' | 'raw';   // 新增
}) =>
  request.post<{
    status_code: number;
    headers: Record<string, string>;
    body: string;
    latency_ms: number;
  }>('/config/proxy-test', params);

/** 获取百度 Access Token */
export const getBaiduToken = () =>
  request.post<{
    access_token: string;
    expires_in: number;
    scope: string;
    source: 'fresh' | 'cache';
  }>('/config/baidu-token');