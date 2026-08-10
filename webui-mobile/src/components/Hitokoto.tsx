// webui-mobile/src/components/Hitokoto.tsx
/**
 * "一言"展示组件（移动端版）
 * - 从 v1.hitokoto.cn 获取随机句子
 * - 刷新 / 复制功能
 * - 8 秒超时自动中止，失败回退默认句子
 */

import React, { useEffect, useState, useCallback } from 'react';
import { Card, Button, SpinLoading, Toast } from 'antd-mobile';
import { RedoOutline, ContentOutline } from 'antd-mobile-icons';

interface HitokotoData {
  hitokoto: string;
  from: string;
  from_who: string | null;
}

const DEFAULT_HITOKOTO: HitokotoData = {
  hitokoto: '凡是过往，皆为序章。',
  from: '《暴风雨》',
  from_who: '莎士比亚',
};

const Hitokoto: React.FC = () => {
  const [data, setData] = useState<HitokotoData | null>(null);
  const [loading, setLoading] = useState(false);

  const fetchHitokoto = useCallback(async () => {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => {
      controller.abort();
    }, 8000);

    setLoading(true);
    try {
      const response = await fetch('https://v1.hitokoto.cn/', {
        signal: controller.signal,
      });
      if (!response.ok) {
        throw new Error(`网络响应异常，状态码: ${response.status}`);
      }
      const json = (await response.json()) as HitokotoData;
      setData(json);
    } catch (err) {
      console.error('[Hitokoto] 获取一言失败:', err);
      setData(null);
    } finally {
      clearTimeout(timeoutId);
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchHitokoto();
  }, [fetchHitokoto]);

  const copyText = async () => {
    if (!data) return;
    const line = `${data.hitokoto} —— ${data.from} ${data.from_who ?? ''}`.trim();
    const done = () => Toast.show({ icon: 'success', content: '已复制到剪贴板' });
    const fail = () => Toast.show({ icon: 'fail', content: '复制失败' });
    try {
      // Android WebView 中 navigator.clipboard 常不可用（非安全上下文/权限受限），失败时降级
      if (!navigator.clipboard?.writeText) throw new Error('no clipboard API');
      await navigator.clipboard.writeText(line);
      done();
    } catch {
      try {
        // 降级方案：隐藏 textarea + execCommand('copy')，移动端 WebView 兼容性最佳
        const textarea = document.createElement('textarea');
        textarea.value = line;
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.focus();
        textarea.select();
        const ok = document.execCommand('copy');
        document.body.removeChild(textarea);
        if (!ok) throw new Error('execCommand copy failed');
        done();
      } catch {
        fail();
      }
    }
  };

  const display = data ?? DEFAULT_HITOKOTO;

  return (
    <Card
      title="一言"
      extra={
        <div style={{ display: 'flex', gap: 8 }}>
          <Button
            size="mini"
            color="primary"
            fill="outline"
            onClick={fetchHitokoto}
            loading={loading}
          >
            <RedoOutline style={{ marginRight: 4 }} />
            刷新
          </Button>
          <Button size="mini" color="default" fill="outline" onClick={copyText}>
            <ContentOutline style={{ marginRight: 4 }} />
            复制
          </Button>
        </div>
      }
    >
      {loading ? (
        <div style={{ textAlign: 'center', padding: 24 }}>
          <SpinLoading />
        </div>
      ) : (
        <div style={{ textAlign: 'center', padding: '14px 4px' }}>
          <div
            style={{
              fontSize: 17,
              fontStyle: 'italic',
              lineHeight: 1.7,
            }}
          >
            「{display.hitokoto}」
          </div>
          <div style={{ marginTop: 12, fontSize: 13, color: '#999' }}>
            —— {display.from}
            {display.from_who ? ` (${display.from_who})` : ''}
          </div>
        </div>
      )}
    </Card>
  );
};

export default Hitokoto;
