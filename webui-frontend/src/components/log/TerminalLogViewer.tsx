// webui-frontend/src/components/log/TerminalLogViewer.tsx
/**
 * 实时日志终端视图（xterm.js 只读模式）。
 *
 * 数据来源：GET /api/status/logs/stream（SSE，Bearer JWT 鉴权）
 *  - 连接后先回放最近 200 行，随后每秒增量推送新日志
 *  - 只读终端：禁止用户输入，仅展示
 *  - 自动滚动跟随：用户上翻查看历史时暂停跟随，回到底部后恢复
 *
 * 安全：不缓存 token 到组件状态外，断开连接即 abort。
 */

import React, { useEffect, useRef } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { connectSSE } from '../../utils/sse';

const TAIL_LINES = 200;
const SCROLLBACK = 5000;

// 深色主题，与终端观感一致
const THEME = {
  background: '#0b0e14',
  foreground: '#d4d4d4',
  cursor: '#d4d4d4',
  selectionBackground: '#264f78',
  black: '#1e1e1e',
  red: '#f14c4c',
  green: '#23d18b',
  yellow: '#f5f543',
  blue: '#3b8eea',
  magenta: '#d670d6',
  cyan: '#29b8db',
  white: '#e5e5e5',
};

const TerminalLogViewer: React.FC = () => {
  const containerRef = useRef<HTMLDivElement>(null);
  const terminalRef = useRef<Terminal | null>(null);
  const followRef = useRef(true);

  useEffect(() => {
    if (!containerRef.current) return;

    const term = new Terminal({
      convertEol: true,
      disableStdin: true,
      scrollback: SCROLLBACK,
      fontSize: 12,
      fontFamily: "'JetBrains Mono', 'Cascadia Code', Consolas, monospace",
      theme: THEME,
    });
    terminalRef.current = term;

    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(containerRef.current);

    let disposed = false;
    let abortStream: (() => void) | null = null;

    const doFit = () => {
      if (!disposed) fitAddon.fit();
    };
    doFit();
    const ro = new ResizeObserver(doFit);
    if (containerRef.current) ro.observe(containerRef.current);

    // 滚动跟随：用户上翻（脱离底部）时暂停自动滚动
    term.onScroll(yOffset => {
      const max = term.buffer.active.baseY;
      followRef.current = yOffset >= max - 1;
    });

    const onData = (raw: string) => {
      try {
        const line = JSON.parse(raw) as string;
        const shouldFollow = followRef.current;
        term.writeln(line);
        if (shouldFollow) term.scrollToBottom();
      } catch {
        term.writeln(raw);
      }
    };

    const base = import.meta.env.PROD ? '/webui/api' : '/api';
    const token = localStorage.getItem('token') ?? '';
    abortStream = connectSSE(
      `${base}/status/logs/stream?tail=${TAIL_LINES}`,
      token,
      onData,
      (err) => {
        if (!disposed) {
          term.writeln(`\x1b[31m[日志流已断开，请刷新页面重连]\x1b[0m ${String(err)}`);
        }
      },
    );

    return () => {
      disposed = true;
      abortStream?.();
      ro.disconnect();
      term.dispose();
      terminalRef.current = null;
    };
  }, []);

  return (
    <div
      ref={containerRef}
      style={{ width: '100%', height: '100%', background: THEME.background, borderRadius: 8, overflow: 'hidden' }}
    />
  );
};

export default TerminalLogViewer;
