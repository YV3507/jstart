// webui-frontend/src/pages/Settings/fields/LongTextField.tsx
/**
 * 长文本类型配置字段组件。
 *
 * 使用 TextArea 渲染多行文本配置项（如系统提示词、黑名单关键词等），
 * 提供弹出式大编辑框（Modal）方便编辑大段文本内容。
 * 仅 read_write 可见性的字段显示"编辑"按钮。
 */

import React, { useState } from 'react';
import { Input, Button, Modal, Form } from 'antd';
import { EditOutlined } from '@ant-design/icons';
import type { ConfigItem } from '../../../types';
import FieldWrapper from './FieldWrapper';

interface Props {
  field: string;
  meta: ConfigItem;
}

const LongTextField: React.FC<Props> = ({ field, meta }) => {
  const [longTextModalVisible, setLongTextModalVisible] = useState(false);
  const [longTextModalContent, setLongTextModalContent] = useState('');
  const form = Form.useFormInstance();

  const openLongTextEditor = () => {
    const current = form.getFieldValue(field) || '';
    setLongTextModalContent(current);
    setLongTextModalVisible(true);
  };

  const saveLongTextEdit = () => {
    form.setFieldsValue({ [field]: longTextModalContent });
    setLongTextModalVisible(false);
  };

  const editButton = meta.visibility === 'read_write' ? (
    <Button
      size="small"
      icon={<EditOutlined />}
      onClick={openLongTextEditor}
      style={{ marginLeft: 8, flexShrink: 0 }}
    >
      编辑
    </Button>
  ) : undefined;

  return (
    <>
      <FieldWrapper field={field} meta={meta} extraLabelContent={editButton}>
        <Input.TextArea
          rows={3}
          style={{ fontFamily: 'monospace', fontSize: 12, resize: 'vertical' }}
        />
      </FieldWrapper>

      <Modal
        title={`编辑 ${field}`}
        open={longTextModalVisible}
        onOk={saveLongTextEdit}
        onCancel={() => setLongTextModalVisible(false)}
        okText="保存"
        cancelText="取消"
        width={700}
      >
        <Input.TextArea
          value={longTextModalContent}
          onChange={(e) => setLongTextModalContent(e.target.value)}
          rows={15}
          style={{ fontFamily: 'monospace', fontSize: 12 }}
        />
      </Modal>
    </>
  );
};

export default LongTextField;