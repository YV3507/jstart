// webui-shared/src/hooks/useBaiduToken.ts
/**
 * 百度 API Token 管理 Hook（桌面端 / 移动端共用）。
 *
 * 调用后端 /api/config/baidu-token 接口获取百度服务（OCR/审核）的 access_token，
 * 后端负责缓存（已获取的 token 在有效期内复用），前端只负责展示获取状态。
 *
 * 用户提示通过 feedback 回调注入：桌面端传入 antd message，移动端传入 antd-mobile Toast。
 */

import { useState, useCallback } from 'react';
import { getBaiduToken } from '../services/connectionTest';

export interface TokenFeedback {
  success: (msg: string) => void;
  error: (msg: string) => void;
  warning: (msg: string) => void;
}

export const useBaiduToken = (feedback: TokenFeedback) => {
  const [baiduToken, setBaiduToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const fetchToken = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getBaiduToken();
      setBaiduToken(res.access_token);
      feedback.success(`Token 获取成功（来源：${res.source === 'fresh' ? '新获取' : '缓存'}）`);
    } catch (err: any) {
      feedback.error(err.response?.data?.detail || '获取百度 Token 失败');
    } finally {
      setLoading(false);
    }
  }, [feedback]);

  const applyTokenToUrl = useCallback(
    (form: any) => {
      if (!baiduToken) {
        feedback.warning('请先获取 Token');
        return;
      }
      let currentUrl = form.getFieldValue('url') || '';
      try {
        const urlObj = new URL(currentUrl);
        urlObj.searchParams.set('access_token', baiduToken);
        form.setFieldsValue({ url: urlObj.toString() });
      } catch {
        const separator = currentUrl.includes('?') ? '&' : '?';
        form.setFieldsValue({ url: `${currentUrl}${separator}access_token=${baiduToken}` });
      }
      feedback.success('已替换 URL 中的 access_token');
    },
    [baiduToken, feedback],
  );

  const copyToken = useCallback(() => {
    if (!baiduToken) return;
    navigator.clipboard.writeText(baiduToken).then(
      () => feedback.success('Token 已复制'),
      () => feedback.error('复制失败'),
    );
  }, [baiduToken, feedback]);

  return { baiduToken, loading, fetchToken, applyTokenToUrl, copyToken };
};
