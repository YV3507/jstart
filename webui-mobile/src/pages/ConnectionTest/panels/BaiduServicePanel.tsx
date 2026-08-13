// webui-mobile/src/pages/ConnectionTest/panels/BaiduServicePanel.tsx
/**
 * 百度云服务连通性测试面板（移动端版）。
 *
 * 测试百度 OCR / 审核等服务的连通性，支持自定义请求 URL 和参数，
 * 返回专用类型 'baidu' 的结果数据。
 */

import React, { useCallback, useState, useEffect } from 'react';
import {
  Form,
  Input,
  TextArea,
  Stepper,
  Selector,
  Button,
  Card,
  Tag,
  Toast,
  ImageUploader,
} from 'antd-mobile';
import type { ImageUploadItem } from 'antd-mobile';
import { proxyTest } from '@shared/services/connectionTest';
import { useBaiduToken, type TokenFeedback } from '@shared/hooks/useBaiduToken';
import { BAIDU_TEMPLATES } from '@shared/utils/connectionTestTemplates';
import { formatJsonField, parseRequestBody, fileToDataUrl } from '@shared/utils/connectionTestUtils';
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
  { label: '表单', value: 'form', description: 'form-urlencoded，百度服务常用' },
  { label: 'JSON', value: 'json' },
  { label: '原始', value: 'raw', description: '自定义文本' },
];

const TOKEN_FEEDBACK: TokenFeedback = {
  success: (m) => Toast.show({ icon: 'success', content: m }),
  error: (m) => Toast.show({ icon: 'fail', content: m }),
  warning: (m) => Toast.show({ content: m }),
};

const BaiduServicePanel: React.FC<Props> = ({ testing, result, onTestStart, onTestEnd }) => {
  const [form] = Form.useForm();
  const { baiduToken, loading: tokenLoading, fetchToken } = useBaiduToken(TOKEN_FEEDBACK);

  const [imageList, setImageList] = useState<ImageUploadItem[]>([]);
  const [needImage, setNeedImage] = useState(false);
  const templateValue = Form.useWatch('template', form);

  // 进入页面时获取 Token
  useEffect(() => {
    fetchToken();
  }, [fetchToken]);

  // Token 就绪后替换 URL 中的占位符
  useEffect(() => {
    if (!baiduToken) return;
    const currentUrl = form.getFieldValue('url');
    if (currentUrl && currentUrl.includes('YOUR_ACCESS_TOKEN')) {
      form.setFieldsValue({
        url: currentUrl.replace('YOUR_ACCESS_TOKEN', baiduToken),
      });
    }
  }, [baiduToken, form]);

  // 选择模板后自动填充并识别是否需要上传图片
  useEffect(() => {
    if (!templateValue) return;
    const tpl = BAIDU_TEMPLATES.find((t) => t.label === templateValue);
    if (!tpl) return;

    const bodyStr =
      tpl.encoding === 'raw' ? tpl.body : JSON.stringify(tpl.body, null, 2);
    let url = tpl.url;
    if (baiduToken) {
      url = tpl.url.replace('YOUR_ACCESS_TOKEN', baiduToken);
    }
    form.setFieldsValue({
      method: tpl.method,
      url,
      body: bodyStr,
      encoding: tpl.encoding || 'form',
    });

    const requiresImage =
      typeof tpl.body === 'object' &&
      tpl.body !== null &&
      'image' in tpl.body &&
      !!tpl.body.image;
    setNeedImage(requiresImage);
    setImageList([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [templateValue, form]);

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

  // 选择图片 → 自动转 Base64 并注入请求体 image 字段
  const handleImageChange = (files: ImageUploadItem[]) => {
    setImageList(files);
    const last = files[files.length - 1];
    if (!last?.url) return;
    const base64 = last.url.split(',')[1] || last.url;

    const currentBody = form.getFieldValue('body') || '';
    try {
      const bodyObj = JSON.parse(currentBody);
      bodyObj.image = base64;
      form.setFieldsValue({ body: JSON.stringify(bodyObj, null, 2) });
    } catch {
      form.setFieldsValue({ body: JSON.stringify({ image: base64 }, null, 2) });
    }
    Toast.show({
      icon: 'success',
      content: `图片已加载（约 ${Math.round(base64.length / 1024)} KB）`,
    });
  };

  const encoding = Form.useWatch('encoding', form);

  return (
    <div>
      <Card title="百度云服务连通性测试" className="card-gap">
        <Form
          form={form}
          initialValues={{ method: 'POST', timeout: 10, encoding: 'form' }}
        >
          <Form.Item name="template" label="服务模板">
            <Selector
              columns={1}
              options={BAIDU_TEMPLATES.map((t) => ({
                label: t.label,
                value: t.label,
                description: t.desc,
              }))}
            />
          </Form.Item>

          {needImage && (
            <Form.Item
              label="图片上传"
              help="支持 jpg / png / bmp，转换后自动填入请求体的 image 字段"
            >
              <ImageUploader
                value={imageList}
                onChange={handleImageChange}
                upload={async (file) => ({ url: await fileToDataUrl(file) })}
                accept="image/jpeg,image/png,image/bmp"
                maxCount={1}
              />
            </Form.Item>
          )}

          <Form.Item name="method" label="请求方法" rules={[{ required: true }]}>
            <Selector columns={2} options={METHOD_OPTIONS} />
          </Form.Item>

          <Form.Item
            name="url"
            label={
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                <span>目标 URL</span>
                {tokenLoading ? (
                  <Tag color="primary" fill="outline">
                    获取中...
                  </Tag>
                ) : baiduToken ? (
                  <Tag color="success" fill="outline">
                    Token 已就绪
                  </Tag>
                ) : (
                  <Tag fill="outline">等待 Token</Tag>
                )}
              </div>
            }
            rules={[{ required: true, message: '请输入目标 URL' }]}
          >
            <Input placeholder="https://..." clearable />
          </Form.Item>

          <Form.Item name="encoding" label="编码模式">
            <Selector columns={1} options={ENCODING_OPTIONS} />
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

export default BaiduServicePanel;
