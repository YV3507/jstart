// webui-frontend/src/pages/Settings/fields/ListField.tsx
/**
 * 列表类型配置字段组件。
 *
 * 使用 Select（多选模式）渲染列表型配置项，如白名单 ID、黑名单列表等。
 * 支持"批量编辑"模式：弹窗中每行一个值，按换行符分割。
 *
 * 配置项如 ADMIN_IDS、ALLOWED_GROUP_IDS 等使用此组件。
 */

import React, { useState } from 'react';
import { Select, Button, Modal, Input, Typography, Form } from 'antd';
import { EditOutlined } from '@ant-design/icons';
import type { ConfigItem } from '../../../types';
import FieldWrapper from './FieldWrapper';

const { Text } = Typography;

/** ListField 组件 Props */
interface Props {
  /** 配置字段名称 */
  field: string;
  /** 字段元数据 */
  meta: ConfigItem;
  /** 是否显示批量编辑按钮（由上层判断，如管理员 ID 列表需要此功能） */
  showBulkEdit?: boolean;
}

const ListField: React.FC<Props> = ({ field, meta, showBulkEdit = false }) => {
  const [bulkVisible, setBulkVisible] = useState(false);
  const [bulkText, setBulkText] = useState('');
  const form = Form.useFormInstance();

  const openBulkEditor = () => {
    const current = form.getFieldValue(field);
    const list = Array.isArray(current) ? current : [];
    setBulkText(list.join('\n'));
    setBulkVisible(true);
  };

  const applyBulkEdit = () => {
    const lines = bulkText
      .split('\n')
      .map((s) => s.trim())
      .filter((s) => s !== '');
    form.setFieldsValue({ [field]: lines });
    setBulkVisible(false);
  };

  const bulkButton = showBulkEdit ? (
    <Button
      size="small"
      icon={<EditOutlined />}
      onClick={openBulkEditor}
      style={{ marginLeft: 8, flexShrink: 0 }}
    >
      批量编辑
    </Button>
  ) : undefined;

  return (
    <>
      <FieldWrapper
        field={field}
        meta={meta}
        extraLabelContent={bulkButton}
        getValueFromEvent={(value: string[]) => value}
        getValueProps={(value: string[] | undefined) => ({
          value: value ?? [],
        })}
        style={{ maxHeight: 100, overflowY: 'auto' }}
      >
        <Select
          mode="tags"
          placeholder="输入后回车"
          style={{ width: '100%' }}
          tokenSeparators={[',']}
          maxTagCount="responsive"
          getPopupContainer={() => document.body}
        />
      </FieldWrapper>

      {showBulkEdit && (
        <Modal
          title={`批量编辑 ${field}`}
          open={bulkVisible}
          onOk={applyBulkEdit}
          onCancel={() => setBulkVisible(false)}
          okText="应用"
          cancelText="取消"
          width={600}
        >
          <Text type="secondary" style={{ display: 'block', marginBottom: 8 }}>
            每行一个词，保存后将替换当前列表。
          </Text>
          <Input.TextArea
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            rows={12}
            style={{ fontFamily: 'monospace' }}
          />
        </Modal>
      )}
    </>
  );
};

export default ListField;