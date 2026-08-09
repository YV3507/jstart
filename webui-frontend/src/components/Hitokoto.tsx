// webui-frontend/src/components/Hitokoto.tsx
/**
 * "一言"展示组件。
 *
 * 从 v1.hitokoto.cn 获取随机句子并展示，支持：
 *  - 刷新按钮重新获取
 *  - 复制按钮将当前句子复制到剪贴板
 *  - 请求超时自动中止（8 秒）
 *  - 网络失败时使用默认句子回退
 *
 * @remarks 修复：成功响应中缺失字段时不再错误地回退到默认值。
 * 请求使用 AbortController 控制超时，组件卸载时自动清理未完成的请求。
 */
import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Card, Button, Typography, Space, Spin, App } from 'antd';
import { ReloadOutlined, CopyOutlined } from '@ant-design/icons';

const { Text } = Typography;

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
  const controllerRef = useRef<AbortController | null>(null);
  const { message } = App.useApp();

  const fetchHitokoto = useCallback(async () => {
    // 快速连点刷新：中止上一个在途请求，避免旧响应覆盖新结果
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    const timeoutId = setTimeout(() => {
      console.warn('[Hitokoto] 请求超时，已自动中止');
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
    } catch (err: any) {
      // 主动中止（超时/换新请求）不视为失败，不覆盖当前数据
      if (err?.name === 'AbortError') return;
      console.error('[Hitokoto] 获取一言失败:', err);
      // 失败时将 data 置为 null，以便正确显示默认句子
      setData(null);
    } finally {
      clearTimeout(timeoutId);
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchHitokoto();
    // 组件卸载时中止在途请求，避免卸载后 setState
    return () => controllerRef.current?.abort();
  }, [fetchHitokoto]);

  const copyText = () => {
    if (!data) return;
    const line = `${data.hitokoto} —— ${data.from} ${data.from_who ?? ''}`.trim();
    navigator.clipboard.writeText(line).then(
      () => message.success('已复制到剪贴板'),
      () => message.error('复制失败'),
    );
  };

  // 只有当请求成功（data 非 null）时才使用真实数据，否则使用默认句子
  const display = data ?? DEFAULT_HITOKOTO;

  return (
    <Card
      title="一言"
      variant="outlined"
      extra={
        <Space>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={fetchHitokoto}
            loading={loading}
          >
            刷新
          </Button>
          <Button size="small" icon={<CopyOutlined />} onClick={copyText}>
            复制
          </Button>
        </Space>
      }
    >
      {loading ? (
        <div style={{ textAlign: 'center', padding: 30 }}>
          <Spin />
        </div>
      ) : (
        <div style={{ textAlign: 'center', padding: '16px 8px' }}>
          <Text
            style={{
              fontSize: 20,
              fontStyle: 'italic',
              lineHeight: 1.8,
              display: 'block',
            }}
          >
            「{display.hitokoto}」
          </Text>
          <div style={{ marginTop: 16 }}>
            <Text type="secondary" strong>
              —— {display.from}
            </Text>
            {display.from_who && (
              <Text type="secondary" style={{ marginLeft: 8 }}>
                ({display.from_who})
              </Text>
            )}
          </div>
        </div>
      )}
    </Card>
  );
};

export default Hitokoto;