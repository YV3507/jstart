// webui-frontend/src/components/TestPanelLayout.tsx
/**
 * 测试面板统一左右分栏布局。
 *
 * 消除各测试面板中重复的左右分栏结构，
 * 左侧放置表单/配置区，右侧放置结果展示区。
 * 使用 Ant Design Row/Col 栅格系统实现响应式布局。
 */

import React from 'react';
import { Row, Col } from 'antd';

/** TestPanelLayout 组件 Props */
interface Props {
  /** 左侧表单/配置区域 */
  left: React.ReactNode;
  /** 右侧结果展示区域 */
  right: React.ReactNode;
  /** 左侧所占栅格数，默认 12 */
  leftSpan?: number;
  /** 右侧所占栅格数，默认 12 */
  rightSpan?: number;
}

const TestPanelLayout: React.FC<Props> = ({
  left,
  right,
  leftSpan = 12,
  rightSpan = 12,
}) => {
  return (
    <Row gutter={0} style={{ height: '100%' }}>
      <Col
        span={leftSpan}
        style={{
          paddingRight: 24,
          borderRight: '2px solid #e8e8e8',
          overflowY: 'auto',
          maxHeight: 'calc(100vh - 320px)',
        }}
      >
        {left}
      </Col>
      <Col span={rightSpan} style={{ paddingLeft: 24 }}>
        {right}
      </Col>
    </Row>
  );
};

export default TestPanelLayout;