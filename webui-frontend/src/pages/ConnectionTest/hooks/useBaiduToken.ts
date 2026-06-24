// webui-frontend/src/pages/ConnectionTest/hooks/useBaiduToken.ts
/**
 * 百度 API Token 管理 Hook。
 *
 * 调用后端 /api/config/baidu-token 接口获取百度服务（OCR/审核）的 access_token，
 * 后端负责缓存（已获取的 token 在有效期内复用），前端只负责展示获取状态。
 */

import { useState, useCallback } from 'react';
import { message } from 'antd';
import { getBaiduToken } from '../../../services/connectionTest';

export const useBaiduToken = () => {
  const [baiduToken, setBaiduToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const fetchToken = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getBaiduToken();
      setBaiduToken(res.access_token);
      message.success(`Token 获取成功（来源：${res.source === 'fresh' ? '新获取' : '缓存'}）`);
    } catch (err: any) {
      message.error(err.response?.data?.detail || '获取百度 Token 失败');
    } finally {
      setLoading(false);
    }
  }, []);

  const applyTokenToUrl = useCallback(
    (form: any) => {
      if (!baiduToken) {
        message.warning('请先获取 Token');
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
      message.success('已替换 URL 中的 access_token');
    },
    [baiduToken],
  );

  const copyToken = useCallback(() => {
    if (!baiduToken) return;
    navigator.clipboard.writeText(baiduToken).then(
      () => message.success('Token 已复制'),
      () => message.error('复制失败'),
    );
  }, [baiduToken]);

  return { baiduToken, loading, fetchToken, applyTokenToUrl, copyToken };
};