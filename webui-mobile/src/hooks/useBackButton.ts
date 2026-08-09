// webui-mobile/src/hooks/useBackButton.ts
/**
 * Android 硬件返回键处理（Phase 5 ②）
 * - 历史可回退时优先退栈（window.history.back()）
 * - 无法回退（如登录页、首页根路径）时最小化 App
 * - 仅原生环境生效，浏览器 dev 下自动忽略
 */
import { useEffect } from 'react';
import { Capacitor, type PluginListenerHandle } from '@capacitor/core';
import { App as CapacitorApp } from '@capacitor/app';

export function useBackButton(active: boolean): void {
  useEffect(() => {
    if (!active || !Capacitor.isNativePlatform()) return;

    let handle: PluginListenerHandle | undefined;
    let disposed = false;

    void CapacitorApp.addListener('backButton', ({ canGoBack }) => {
      if (canGoBack) {
        window.history.back();
      } else {
        void CapacitorApp.minimizeApp();
      }
    }).then((h) => {
      if (disposed) {
        void h.remove();
      } else {
        handle = h;
      }
    });

    return () => {
      disposed = true;
      handle?.remove();
    };
  }, [active]);
}
