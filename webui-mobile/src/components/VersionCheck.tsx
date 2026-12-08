// webui-mobile/src/components/VersionCheck.tsx
/**
 * 版本检查组件（移动端）
 * - 拉取服务器 GET /app/version，与本地 APK 版本（__APP_VERSION__）比对
 * - 有新版本：醒目横幅提示；版本一致：底部一行小字；服务器不可达：静默
 */

import React, { useEffect, useState } from 'react';
import { Toast } from 'antd-mobile';
import { getAppVersion, type AppVersionInfo } from '../services/appVersion';
import { downloadAndInstall, isNativePlatform } from '../native';

const APP_VERSION = __APP_VERSION__;

/** 语义化版本比较：a > b 返回正数，a < b 返回负数，相等返回 0 */
function compareVersions(a: string, b: string): number {
  const pa = a.split('.').map((n) => parseInt(n, 10) || 0);
  const pb = b.split('.').map((n) => parseInt(n, 10) || 0);
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i++) {
    const va = pa[i] ?? 0;
    const vb = pb[i] ?? 0;
    if (va !== vb) return va - vb;
  }
  return 0;
}

const VersionCheck: React.FC = () => {
  const [serverInfo, setServerInfo] = useState<AppVersionInfo | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAppVersion()
      .then((info) => {
        if (!cancelled) setServerInfo(info);
      })
      .catch(() => {
        // 服务器不可达时不打扰用户，静默
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!serverInfo) return null;

  // 服务器配置项关闭版本检查时不显示任何内容
  if (!serverInfo.check_enabled) return null;

  const outdated = compareVersions(APP_VERSION, serverInfo.version) < 0;

  const handleDownload = (url: string) => {
    if (!isNativePlatform()) return;
    void downloadAndInstall(url).catch(() => {
      Toast.show('下载失败，请检查网络或稍后重试');
    });
  };

  if (outdated) {
    return (
      <div
        className="card-gap"
        style={{
          background: '#fff7e6',
          borderRadius: 12,
          padding: '10px 14px',
          border: '1px solid #ffd591',
          fontSize: 13,
          color: '#ad6800',
        }}
      >
        发现新版本 <b>v{serverInfo.version}</b>（当前 v{APP_VERSION}），
        {serverInfo.download_url ? (
          <a
            href={serverInfo.download_url}
            style={{ color: '#d46b08' }}
            onClick={(event) => {
              if (isNativePlatform()) {
                event.preventDefault();
                handleDownload(serverInfo.download_url!);
              }
            }}
          >
            点击下载新 APK
          </a>
        ) : (
          <>请前往分发渠道获取更新版 APK</>
        )}
      </div>
    );
  }

  return (
    <div
      className="card-gap"
      style={{ textAlign: 'center', fontSize: 12, color: '#bbb' }}
    >
      Jstart v{APP_VERSION} · 服务器 v{serverInfo.version} · 已是最新
    </div>
  );
};

export default VersionCheck;
