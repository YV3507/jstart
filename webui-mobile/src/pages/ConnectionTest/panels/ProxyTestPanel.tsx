// webui-mobile/src/pages/ConnectionTest/panels/ProxyTestPanel.tsx
/**
 * 通用代理/API 连通性测试面板（移动端版）。
 *
 * 支持自定义 HTTP 方法、URL、请求头、请求体，
 * 可测试任意 HTTP 端点的连通性和响应时间。
 */

import React, { useCallback, useEffect } from 'react';
import { Form, Input, TextArea, Stepper, Selector, Button, Card, Toast } from 'antd-mobile';
import { proxyTest } from '@shared/services/connectionTest';
import { GENERAL_PROXY_TEMPLATES } from '@shared/utils/connectionTestTemplates';
import { formatJsonField, parseRequestBody, parseHeaders } from '@shared/utils/connectionTestUtils';
import ResultView from '../ResultView';
import type { TestResult } from '@shared/types';

interface Props {
  testing: boolean;
  result: TestResult | null;
  onTestStart: () => void;
  onTestEnd: (result: TestResult) => void;
}

const METHOD_OPTIONS = [
  { label: 'GET', value: 'GET' },
  { label: 'POST', value: 'POST' },
];

const ENCODING_OPTIONS = [
  { label: 'JSON', value: 'json', description: 'REST 接口常用' },
  { label: '表单', value: 'form', description: 'form-urlencoded' },
  { label: '原始', value: 'raw', description: '自定义文本' },
];

const ProxyTestPanel: React.FC<Props> = ({ testing, result, onTestStart, onTestEnd }) => {
  const [form] = Form.useForm();
  const templateValue = Form.useWatch('template', form);

  // 选择模板后自动填充方法 / URL / 请求头 / 请求体
  useEffect(() => {
    if (!templateValue) return;
    const tpl = GENERAL_PROXY_TEMPLATES.find((t) => t.label === templateValue);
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
  }, [templateValue, form]);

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

  const encoding = Form.useWatch('encoding', form);

  return (
    <div>
      <Card title="通用代理连通性测试" className="card-gap">
        <Form
          form={form}
          initialValues={{ method: 'POST', timeout: 10, encoding: 'json' }}
        >
          <Form.Item name="template" label="服务模板" help="仅限白名单域名，可使用占位符如 {LLM_API_KEY}">
            <Selector
              columns={1}
              options={GENERAL_PROXY_TEMPLATES.map((t) => ({
                label: t.label,
                value: t.label,
                description: t.desc,
              }))}
            />
          </Form.Item>

          <Form.Item name="method" label="请求方法" rules={[{ required: true }]}>
            <Selector columns={2} options={METHOD_OPTIONS} />
          </Form.Item>

          <Form.Item
            name="url"
            label="目标 URL"
            rules={[{ required: true, message: '请输入目标 URL' }]}
          >
            <Input placeholder="https://..." clearable />
          </Form.Item>

          <Form.Item name="encoding" label="编码模式">
            <Selector columns={1} options={ENCODING_OPTIONS} />
          </Form.Item>

          <Form.Item
            name="headers"
            label="请求头（JSON）"
            help={
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <Button
                  size="mini"
                  fill="none"
                  color="primary"
                  onClick={() => formatJsonField(form, 'headers', (m) => Toast.show({ icon: 'fail', content: m }))}
                >
                  格式化 JSON
                </Button>
              </div>
            }
          >
            <TextArea
              placeholder='{"Content-Type": "application/json"}'
              rows={3}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
          </Form.Item>

          <Form.Item
            name="body"
            label={`请求体（${encoding === 'raw' ? '文本' : 'JSON'}）`}
            help={
              encoding !== 'raw' ? (
                <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                  <Button
                    size="mini"
                    fill="none"
                    color="primary"
                    onClick={() => formatJsonField(form, 'body', (m) => Toast.show({ icon: 'fail', content: m }))}
                  >
                    格式化 JSON
                  </Button>
                </div>
              ) : undefined
            }
          >
            <TextArea
              placeholder='{"key": "value"}'
              rows={5}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
          </Form.Item>

          <Form.Item name="timeout" label="超时（秒）">
            <Stepper min={1} max={30} />
          </Form.Item>

          <Button block color="primary" loading={testing} onClick={handleTest}>
            发送请求
          </Button>
        </Form>
      </Card>
      <ResultView result={result} />
    </div>
  );
};

export default ProxyTestPanel;
