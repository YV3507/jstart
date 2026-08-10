// webui-mobile/src/services/appVersion.ts
/**
 * 应用版本检查接口封装
 * - GET /app/version 公开端点（无需登录），返回服务器 Jstart 版本信息
 * - 供 APK 内与本地版本（__APP_VERSION__）比对，判断是否有新版本
 */
import request from '@shared/utils/request';

export interface AppVersionInfo {
  name: string;
  version: string;
  download_url: string | null;
  /** 服务器是否启用版本检查（WebUI 配置项 webui_app_version_check） */
  check_enabled: boolean;
}

/** 获取服务器 Jstart 版本信息 */
export const getAppVersion = (): Promise<AppVersionInfo> => {
  return request.get<AppVersionInfo>('/app/version');
};
