package com.jstart.mobile.plugins;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInfo;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import androidx.activity.result.ActivityResult;
import androidx.core.content.ContextCompat;
import androidx.core.content.FileProvider;
import androidx.core.content.pm.PackageInfoCompat;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.File;

/**
 * Jstart 的 Java 平台能力桥（方案 A）。
 *
 * 只做平台能力，不含业务规则：
 *  - getInfo：PackageManager 版本信息
 *  - scanQr：CameraX + ZXing 原生扫码（ScannerActivity）
 *  - openExternal：系统浏览器打开 http/https
 *  - downloadAndInstall：DownloadManager 下载 APK，完成后交给系统安装器
 *
 * TS 侧入口见 webui-mobile/src/native/index.ts。
 */
@CapacitorPlugin(name = "JstartNative")
public class JstartNativePlugin extends Plugin {

    private static final int API_VERSION = 1;
    private static final String DEFAULT_APK_NAME = "jstart-update.apk";

    private long pendingDownloadId = -1L;
    private boolean receiverRegistered;

    private final BroadcastReceiver downloadReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (intent == null || !DownloadManager.ACTION_DOWNLOAD_COMPLETE.equals(intent.getAction())) {
                return;
            }
            long id = intent.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1L);
            if (id != pendingDownloadId) return;
            installDownloadedApk(id);
        }
    };

    @Override
    public void load() {
        super.load();
        registerDownloadReceiver();
    }

    @Override
    protected void handleOnDestroy() {
        unregisterDownloadReceiver();
        super.handleOnDestroy();
    }

    private void registerDownloadReceiver() {
        if (receiverRegistered) return;
        try {
            ContextCompat.registerReceiver(
                getContext(),
                downloadReceiver,
                new IntentFilter(DownloadManager.ACTION_DOWNLOAD_COMPLETE),
                ContextCompat.RECEIVER_EXPORTED
            );
            receiverRegistered = true;
        } catch (Exception ignored) {
            receiverRegistered = false;
        }
    }

    private void unregisterDownloadReceiver() {
        if (!receiverRegistered) return;
        try {
            getContext().unregisterReceiver(downloadReceiver);
        } catch (IllegalArgumentException ignored) {
            // 已注销或进程重建；无需处理
        } finally {
            receiverRegistered = false;
        }
    }

    @PluginMethod
    public void getInfo(PluginCall call) {
        try {
            String packageName = getContext().getPackageName();
            PackageInfo packageInfo = getContext().getPackageManager().getPackageInfo(packageName, 0);
            JSObject result = new JSObject();
            result.put("apiVersion", API_VERSION);
            result.put("versionName", packageInfo.versionName == null ? "" : packageInfo.versionName);
            result.put("versionCode", PackageInfoCompat.getLongVersionCode(packageInfo));
            result.put("packageName", packageName);
            call.resolve(result);
        } catch (Exception error) {
            call.reject("无法读取应用版本信息", "E_PACKAGE_INFO", error);
        }
    }

    @PluginMethod
    public void scanQr(PluginCall call) {
        if (getActivity() == null) {
            call.reject("当前没有可用的 Activity", "E_NO_ACTIVITY");
            return;
        }
        Intent intent = new Intent(getActivity(), ScannerActivity.class);
        startActivityForResult(call, intent, "scanQrResult");
    }

    @ActivityCallback
    public void scanQrResult(PluginCall call, ActivityResult result) {
        if (call == null) return;
        if (result.getResultCode() != Activity.RESULT_OK || result.getData() == null) {
            call.reject("已取消扫码", "E_CANCELLED");
            return;
        }
        String text = result.getData().getStringExtra(ScannerActivity.EXTRA_RESULT);
        if (text == null || text.trim().isEmpty()) {
            call.reject("扫码结果为空", "E_EMPTY");
            return;
        }
        JSObject data = new JSObject();
        data.put("text", text);
        call.resolve(data);
    }

    @PluginMethod
    public void openExternal(PluginCall call) {
        String url = call.getString("url");
        if (!NativeArgs.isHttpUrl(url)) {
            call.reject("仅允许 http/https URL", "E_INVALID_URL");
            return;
        }
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(intent);
            call.resolve();
        } catch (Exception error) {
            call.reject("没有可打开该链接的应用", "E_NO_HANDLER", error);
        }
    }

    @PluginMethod
    public void downloadAndInstall(PluginCall call) {
        String url = call.getString("url");
        if (!NativeArgs.isHttpUrl(url)) {
            call.reject("仅允许 http/https URL", "E_INVALID_URL");
            return;
        }
        String fileName = NativeArgs.sanitizeFileName(call.getString("fileName", DEFAULT_APK_NAME), DEFAULT_APK_NAME);

        try {
            DownloadManager manager = (DownloadManager) getContext().getSystemService(Context.DOWNLOAD_SERVICE);
            if (manager == null) {
                call.reject("系统下载服务不可用", "E_NO_DOWNLOAD_SERVICE");
                return;
            }

            DownloadManager.Request request = new DownloadManager.Request(Uri.parse(url));
            request.setTitle("Jstart 更新");
            request.setDescription("正在下载新版本 APK");
            request.setMimeType("application/vnd.android.package-archive");
            request.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            request.setDestinationInExternalFilesDir(getContext(), Environment.DIRECTORY_DOWNLOADS, fileName);
            request.setAllowedOverMetered(true);
            request.setAllowedOverRoaming(false);

            pendingDownloadId = manager.enqueue(request);
            registerDownloadReceiver();

            JSObject data = new JSObject();
            data.put("id", pendingDownloadId);
            data.put("status", "enqueued");
            call.resolve(data);
        } catch (Exception error) {
            call.reject("下载任务创建失败", "E_DOWNLOAD_FAILED", error);
        }
    }

    private void installDownloadedApk(long downloadId) {
        DownloadManager manager = (DownloadManager) getContext().getSystemService(Context.DOWNLOAD_SERVICE);
        if (manager == null) return;

        try (Cursor cursor = manager.query(new DownloadManager.Query().setFilterById(downloadId))) {
            if (cursor == null || !cursor.moveToFirst()) return;

            int status = cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS));
            if (status != DownloadManager.STATUS_SUCCESSFUL) return;

            String localUri = cursor.getString(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_LOCAL_URI));
            if (localUri == null) return;

            Uri fileUri = Uri.parse(localUri);
            File apk = new File(fileUri.getPath());
            if (!apk.exists()) return;

            Uri contentUri = FileProvider.getUriForFile(
                getContext(),
                getContext().getPackageName() + ".fileprovider",
                apk
            );

            Intent install = new Intent(Intent.ACTION_VIEW);
            install.setDataAndType(contentUri, "application/vnd.android.package-archive");
            install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(install);
        } catch (Exception error) {
            // 自动拉起安装器失败时，退回系统下载列表，用户可手动点击安装
            try {
                Intent downloads = new Intent(DownloadManager.ACTION_VIEW_DOWNLOADS);
                downloads.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                getContext().startActivity(downloads);
            } catch (Exception ignored) {
                // 无处理方时保持通知栏可点击
            }
        }
    }

}
