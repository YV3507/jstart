// src/components/TestPanelLayout.tsx
// 测试面板统一左右分栏布局，消除各面板中的重复结构

import React from 'react';
import { Row, Col } from 'antd';

interface Props {
  left: React.ReactNode;       // 左侧表单区域
  right: React.ReactNode;      // 右侧结果展示区域
  leftSpan?: number;           // 左侧所占栅格，默认 12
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