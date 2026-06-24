// webui-frontend/src/pages/ConnectionTest/panels/IQSTestPanel.tsx
/**
 * 阿里云 IQS 搜索服务连通性测试面板。
 *
 * 独立搜索测试，返回专用类型 'iqs' 的结果数据。
 */

import React, { useCallback } from 'react';
import { Form, Input, Button, Select, Card, Switch, InputNumber, Typography } from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';
import { proxyTest } from '../../../services/connectionTest';
import TestPanelLayout from '../../../components/TestPanelLayout';
import TestResultView from '../components/TestResultView';
import type { TestResult } from '../../../types';

const { Option } = Select;
const { Text } = Typography;

interface Props {
  defaultEndpoint: string;
  defaultEngineType: string;
  testing: boolean;
  result: TestResult | null;
  onTestStart: () => void;
  onTestEnd: (result: TestResult) => void;
}

const IQSTestPanel: React.FC<Props> = ({
  defaultEndpoint,
  defaultEngineType,
  testing,
  result,
  onTestStart,
  onTestEnd,
}) => {
  const [form] = Form.useForm();

  const handleTest = useCallback(async () => {
    onTestStart();
    try {
      const values = await form.validateFields();
      const url = `${values.endpoint || defaultEndpoint}/search/unified`;
      const headers = {
        'Content-Type': 'application/json',
        Authorization: 'Bearer {ALIYUN_IQS_API_KEY}',
      };
      const body = {
        query: values.query,
        engineType: values.engineType || defaultEngineType,
        numResults: values.numResults || 5,
        contents: {
          mainText: values.mainText ?? true,
          markdownText: values.markdownText ?? false,
          summary: values.summary ?? false,
          rerankScore: values.rerankScore ?? true,
        },
      };
      const res = await proxyTest({
        method: 'POST',
        url,
        headers,
        body,
        timeout: values.timeout || 10,
        encoding: 'json',
      });
      onTestEnd({ type: 'iqs', data: res });
    } catch (err: any) {
      onTestEnd({
        type: 'iqs',
        data: null as any,
        error: err.response?.data?.detail || err.message,
      });
    }
  }, [form, defaultEndpoint, defaultEngineType, onTestStart, onTestEnd]);

  return (
    <TestPanelLayout
      left={
        <Card bordered={false} style={{ background: '#fafafa' }}>
          <Form
            form={form}
            layout="vertical"
            initialValues={{
              endpoint: defaultEndpoint,
              query: '杭州美食',
              engineType: defaultEngineType || 'LiteAdvanced',
              numResults: 5,
              timeout: 10,
              mainText: true,
              markdownText: false,
              summary: false,
              rerankScore: true,
            }}
          >
            <Form.Item
              name="endpoint"
              label="服务端点"
              tooltip="阿里云IQS服务地址，一般无需修改"
            >
              <Input placeholder="https://cloud-iqs.aliyuncs.com" />
            </Form.Item>

            <Form.Item
              name="engineType"
              label="搜索引擎类型"
              tooltip="LiteAdvanced: 低延迟轻量版 | Generic: 标准版 | Deep: 深度版（延迟较高）"
              rules={[{ required: true }]}
            >
              <Select>
                <Option value="LiteAdvanced">轻量版 (LiteAdvanced) — 平均500ms</Option>
                <Option value="Generic">标准版 (Generic)</Option>
                <Option value="Deep">深度版 (Deep) — 延迟8~12s</Option>
              </Select>
            </Form.Item>

            <Form.Item
              name="query"
              label="搜索关键词"
              rules={[{ required: true, message: '请输入搜索词' }]}
            >
              <Input placeholder="例如：杭州美食" />
            </Form.Item>

            <Form.Item
              name="numResults"
              label="返回结果数量"
              tooltip="一次搜索返回的最大网页条数"
            >
              <InputNumber min={1} max={20} style={{ width: '100%' }} />
            </Form.Item>

            <Form.Item label="返回内容控制 (contents)">
              <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>
                根据需要开启或关闭对应字段，以减少 token 消耗
              </Text>
              <Form.Item name="mainText" valuePropName="checked" style={{ marginBottom: 8 }}>
                <Switch checkedChildren="正文" unCheckedChildren="正文" />{' '}
                <Text type="secondary">— 网页正文内容（消耗 token 较多）</Text>
              </Form.Item>
              <Form.Item name="markdownText" valuePropName="checked" style={{ marginBottom: 8 }}>
                <Switch checkedChildren="MD" unCheckedChildren="MD" />{' '}
                <Text type="secondary">— Markdown 格式文本</Text>
              </Form.Item>
              <Form.Item name="summary" valuePropName="checked" style={{ marginBottom: 8 }}>
                <Switch checkedChildren="摘要" unCheckedChildren="摘要" />{' '}
                <Text type="secondary">— 网页摘要</Text>
              </Form.Item>
              <Form.Item name="rerankScore" valuePropName="checked" style={{ marginBottom: 0 }}>
                <Switch checkedChildren="重排序" unCheckedChildren="重排序" />{' '}
                <Text type="secondary">— 重排序分数（有助于评估结果相关性）</Text>
              </Form.Item>
            </Form.Item>

            <Form.Item name="timeout" label="超时（秒）" tooltip="深度版建议 15s 以上">
              <Select>
                <Option value={5}>5</Option>
                <Option value={10}>10</Option>
                <Option value={15}>15</Option>
                <Option value={20}>20</Option>
              </Select>
            </Form.Item>

            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={testing}
              onClick={handleTest}
              block
            >
              开始搜索
            </Button>
          </Form>
        </Card>
      }
      right={<TestResultView result={result} />}
    />
  );
};

export default IQSTestPanel;