// webui-frontend/src/pages/ConnectionTest/panels/BaiduServicePanel.tsx
/**
 * 百度云服务连通性测试面板。
 *
 * 测试百度 OCR / 审核等服务的连通性，支持自定义请求 URL 和参数，
 * 返回专用类型 'baidu' 的结果数据。
 */

import React, { useCallback, useState, useEffect, useMemo } from 'react';
import {
  Form,
  Input,
  InputNumber,
  Button,
  Select,
  Card,
  Space,
  Typography,
  Tooltip,
  Upload,
  App,
} from 'antd';
import type { RcFile } from 'antd/es/upload/interface';
import {
  ThunderboltOutlined,
  FormatPainterOutlined,
  QuestionCircleOutlined,
  PlusOutlined,
  CheckCircleOutlined,
  LoadingOutlined,
} from '@ant-design/icons';
import { proxyTest } from '@shared/services/connectionTest';
import { useBaiduToken } from '@shared/hooks/useBaiduToken';
import { BAIDU_TEMPLATES } from '@shared/utils/connectionTestTemplates';
import { formatJsonField, parseRequestBody, fileToBase64 } from '@shared/utils/connectionTestUtils';
import TestPanelLayout from '../../../components/TestPanelLayout';
import TestResultView from '../components/TestResultView';
import type { TestResult } from '@shared/types';

const { Option } = Select;
const { Text } = Typography;

interface Props {
  testing: boolean;
  result: TestResult | null;
  onTestStart: () => void;
  onTestEnd: (result: TestResult) => void;
}

const BaiduServicePanel: React.FC<Props> = ({ testing, result, onTestStart, onTestEnd }) => {
  const [form] = Form.useForm();
  const { message } = App.useApp();
  const tokenFeedback = useMemo(
    () => ({
      success: (m: string) => message.success(m),
      error: (m: string) => message.error(m),
      warning: (m: string) => message.warning(m),
    }),
    [message],
  );
  const { baiduToken, loading: tokenLoading, fetchToken } = useBaiduToken(tokenFeedback);

  const [imageBase64, setImageBase64] = useState<string>('');
  const [imageLoading, setImageLoading] = useState(false);
  const [needImage, setNeedImage] = useState(false);

  useEffect(() => {
    fetchToken();
  }, []);

  useEffect(() => {
    if (!baiduToken) return;
    const currentUrl = form.getFieldValue('url');
    if (currentUrl && currentUrl.includes('YOUR_ACCESS_TOKEN')) {
      form.setFieldsValue({
        url: currentUrl.replace('YOUR_ACCESS_TOKEN', baiduToken),
      });
    }
  }, [baiduToken, form]);

  const handleTest = useCallback(async () => {
    onTestStart();
    try {
      const values = await form.validateFields();
      const encoding = values.encoding || 'form';

      let body: any;
      try {
        if (encoding === 'raw') {
          body = values.body || '';
        } else {
          body = values.body ? parseRequestBody(values.body) : undefined;
        }
      } catch {
        onTestEnd({ type: 'baidu', data: null, error: '请求体格式无效' });
        return;
      }

      const headers: Record<string, string> = {};
      if (encoding === 'form') {
        headers['Content-Type'] = 'application/x-www-form-urlencoded';
      } else if (encoding === 'json') {
        headers['Content-Type'] = 'application/json';
      }

      const res = await proxyTest({
        method: values.method,
        url: values.url,
        headers,
        body,
        timeout: values.timeout,
        encoding,
      });
      onTestEnd({ type: 'baidu', data: res });
    } catch (err: any) {
      onTestEnd({
        type: 'baidu',
        data: null,
        error: err.response?.data?.detail || err.message,
      });
    }
  }, [form, onTestStart, onTestEnd]);

  const handleTemplate = (label: string) => {
    const tpl = BAIDU_TEMPLATES.find((t) => t.label === label);
    if (!tpl) return;

    const bodyStr =
      tpl.encoding === 'raw' ? tpl.body : JSON.stringify(tpl.body, null, 2);
    form.setFieldsValue({
      method: tpl.method,
      url: tpl.url,
      body: bodyStr,
      encoding: tpl.encoding || 'form',
    });

    if (baiduToken) {
      const urlWithToken = tpl.url.replace('YOUR_ACCESS_TOKEN', baiduToken);
      form.setFieldsValue({ url: urlWithToken });
    }

    const requiresImage =
      typeof tpl.body === 'object' &&
      tpl.body !== null &&
      'image' in tpl.body &&
      !!tpl.body.image;
    setNeedImage(requiresImage);
    setImageBase64('');
  };

  const handleImageUpload = useCallback(
    async (file: RcFile): Promise<false> => {
      setImageLoading(true);
      try {
        const base64 = await fileToBase64(file);
        setImageBase64(base64);

        const currentBody = form.getFieldValue('body') || '';
        try {
          const bodyObj = JSON.parse(currentBody);
          bodyObj.image = base64;
          form.setFieldsValue({ body: JSON.stringify(bodyObj, null, 2) });
        } catch {
          form.setFieldsValue({ body: JSON.stringify({ image: base64 }, null, 2) });
        }

        message.success('图片已加载');
      } catch {
        message.error('图片读取失败');
      } finally {
        setImageLoading(false);
      }
      return false;
    },
    [form, message],
  );

  const urlLabel = (
    <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%' }}>
      <span>目标 URL</span>
      {tokenLoading ? (
        <span style={{ color: '#1677ff' }}>
          <LoadingOutlined style={{ marginRight: 4 }} />
          获取中...
        </span>
      ) : baiduToken ? (
        <span style={{ color: '#52c41a' }}>
          <CheckCircleOutlined style={{ marginRight: 4 }} />
          Token 已就绪
        </span>
      ) : (
        <span style={{ color: '#999' }}>等待 Token</span>
      )}
    </div>
  );

  return (
    <TestPanelLayout
      left={
        <Card bordered={false} style={{ background: '#fafafa' }}>
          <Form
            form={form}
            layout="vertical"
            initialValues={{ method: 'POST', timeout: 10, encoding: 'form' }}
          >
            <Form.Item label="服务模板">
              <Select allowClear placeholder="选择预设" onChange={handleTemplate}>
                {BAIDU_TEMPLATES.map((tpl) => (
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

            {needImage && (
              <Card size="small" title="图片上传" style={{ marginBottom: 16 }}>
                <Space direction="vertical" style={{ width: '100%' }}>
                  <Upload
                    accept="image/jpeg,image/png,image/bmp"
                    showUploadList={false}
                    beforeUpload={handleImageUpload}
                  >
                    <Button icon={<PlusOutlined />} loading={imageLoading}>
                      选择图片（自动转 Base64）
                    </Button>
                  </Upload>
                  {imageBase64 && (
                    <>
                      <Text type="success">
                        图片已加载（约 {Math.round(imageBase64.length / 1024)} KB）
                      </Text>
                      <img
                        src={`data:image/jpeg;base64,${imageBase64}`}
                        alt="预览"
                        style={{ maxWidth: '100%', maxHeight: 150, objectFit: 'contain' }}
                      />
                    </>
                  )}
                  <Text type="secondary" style={{ fontSize: 11 }}>
                    支持 jpg / png / bmp，转换后自动填入请求体的 image 字段
                  </Text>
                </Space>
              </Card>
            )}

            <Form.Item name="method" label="请求方法" rules={[{ required: true }]}>
              <Select>
                <Option value="GET">GET</Option>
                <Option value="POST">POST</Option>
              </Select>
            </Form.Item>

            <Form.Item
              name="url"
              label={urlLabel}
              rules={[{ required: true, type: 'url' }]}
            >
              <Input />
            </Form.Item>

            <Form.Item
              name="encoding"
              label="编码模式"
              tooltip="百度服务通常使用表单编码 (form)"
            >
              <Select>
                <Option value="form">表单 (form-urlencoded)</Option>
                <Option value="json">JSON</Option>
                <Option value="raw">原始 (raw)</Option>
              </Select>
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

export default BaiduServicePanel;