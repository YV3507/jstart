// webui-frontend/src/pages/ConnectionTest/panels/ProxyTestPanel.tsx
/**
 * 通用代理/API 连通性测试面板。
 *
 * 支持自定义 HTTP 方法、URL、请求头、请求体，
 * 可测试任意 HTTP 端点的连通性和响应时间。
 */

import React, { useCallback } from 'react';
import {
  Form,
  Input,
  InputNumber,
  Button,
  Select,
  Typography,
  Space,
  Tooltip,
  Card,
  message,
} from 'antd';
import {
  ThunderboltOutlined,
  FormatPainterOutlined,
  QuestionCircleOutlined,
} from '@ant-design/icons';
import { proxyTest } from '@shared/services/connectionTest';
import { GENERAL_PROXY_TEMPLATES } from '@shared/utils/connectionTestTemplates';
import { formatJsonField, parseRequestBody, parseHeaders } from '@shared/utils/connectionTestUtils';
import TestPanelLayout from '../../../components/TestPanelLayout';
import TestResultView from '../components/TestResultView';
import type { TestResult } from '@shared/types';

const { Option } = Select;
const { Paragraph } = Typography;

interface Props {
  testing: boolean;
  result: TestResult | null;
  onTestStart: () => void;
  onTestEnd: (result: TestResult) => void;
}

const ProxyTestPanel: React.FC<Props> = ({ testing, result, onTestStart, onTestEnd }) => {
  const [form] = Form.useForm();

  const handleTest = useCallback(async () => {
    onTestStart();
    try {
      const values = await form.validateFields();
      let body: any;
      const encoding = values.encoding || 'json';

      try {
        if (encoding === 'raw') {
          body = values.body || '';
        } else {
          body = values.body ? parseRequestBody(values.body) : undefined;
        }
      } catch {
        onTestEnd({
          type: 'proxy',
          data: null,
          error: '请求体格式无效：' + (encoding === 'raw' ? '应为字符串' : 'JSON 解析失败'),
        });
        return;
      }

      let headers: Record<string, string> | undefined;
      try {
        headers = parseHeaders(values.headers || '');
      } catch {
        onTestEnd({ type: 'proxy', data: null, error: '请求头 JSON 格式错误' });
        return;
      }

      const res = await proxyTest({
        method: values.method,
        url: values.url,
        headers,
        body,
        timeout: values.timeout,
        encoding,
      });
      onTestEnd({ type: 'proxy', data: res });
    } catch (err: any) {
      onTestEnd({
        type: 'proxy',
        data: null,
        error: err.response?.data?.detail || err.message,
      });
    }
  }, [form, onTestStart, onTestEnd]);

  const handleTemplate = (label: string) => {
    const tpl = GENERAL_PROXY_TEMPLATES.find((t) => t.label === label);
    if (!tpl) return;
    const bodyStr =
      tpl.encoding === 'raw' ? tpl.body : JSON.stringify(tpl.body, null, 2);
    form.setFieldsValue({
      method: tpl.method,
      url: tpl.url,
      headers: JSON.stringify(tpl.headers || {}, null, 2),
      body: bodyStr,
      encoding: tpl.encoding || 'json',
    });
  };

  return (
    <TestPanelLayout
      left={
        <Card bordered={false} style={{ background: '#fafafa' }}>
          <Form
            form={form}
            layout="vertical"
            initialValues={{ method: 'POST', timeout: 10, encoding: 'json' }}
          >
            <Form.Item label="服务模板">
              <Select allowClear placeholder="选择预设" onChange={handleTemplate}>
                {GENERAL_PROXY_TEMPLATES.map((tpl) => (
                  <Option key={tpl.label} value={tpl.label}>
                    <Space>
                      <span>{tpl.label}</span>
                      <Tooltip title={tpl.desc}>
                        <QuestionCircleOutlined style={{ color: '#aaa' }} />
                      </Tooltip>
                    </Space>
                  </Option>
                ))}
              </Select>
            </Form.Item>
            <Paragraph type="secondary" style={{ fontSize: 12, marginTop: -8 }}>
              仅限白名单域名，可使用占位符如 {'{LLM_API_KEY}'}
            </Paragraph>

            <Form.Item name="method" label="请求方法" rules={[{ required: true }]}>
              <Select>
                <Option value="GET">GET</Option>
                <Option value="POST">POST</Option>
              </Select>
            </Form.Item>
            <Form.Item
              name="url"
              label="目标 URL"
              rules={[{ required: true, type: 'url' }]}
            >
              <Input placeholder="https://..." />
            </Form.Item>

            <Form.Item
              name="encoding"
              label="编码模式"
              tooltip="form 用于表单，json 用于 REST，raw 用于自定义文本"
            >
              <Select>
                <Option value="json">JSON</Option>
                <Option value="form">表单 (form-urlencoded)</Option>
                <Option value="raw">原始 (raw)</Option>
              </Select>
            </Form.Item>

            <Form.Item
              name="headers"
              label={
                <Space>
                  <span>请求头（JSON）</span>
                  <Button
                    size="small"
                    type="link"
                    icon={<FormatPainterOutlined />}
                    onClick={() => formatJsonField(form, 'headers', (m) => message.error(m))}
                  >
                    格式化
                  </Button>
                </Space>
              }
            >
              <Input.TextArea rows={3} style={{ fontFamily: 'monospace', fontSize: 12 }} />
            </Form.Item>

            <Form.Item
              name="body"
              label={
                <Space>
                  <span>
                    请求体（
                    {form.getFieldValue('encoding') === 'raw' ? '文本' : 'JSON'}）
                  </span>
                  {form.getFieldValue('encoding') !== 'raw' && (
                    <Button
                      size="small"
                      type="link"
                      icon={<FormatPainterOutlined />}
                      onClick={() => formatJsonField(form, 'body', (m) => message.error(m))}
                    >
                      格式化
                    </Button>
                  )}
                </Space>
              }
            >
              <Input.TextArea rows={5} style={{ fontFamily: 'monospace', fontSize: 12 }} />
            </Form.Item>

            <Form.Item name="timeout" label="超时（秒）">
              <InputNumber min={1} max={30} style={{ width: '100%' }} />
            </Form.Item>
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={testing}
              onClick={handleTest}
              block
            >
              发送请求
            </Button>
          </Form>
        </Card>
      }
      right={<TestResultView result={result} />}
    />
  );
};

export default ProxyTestPanel;