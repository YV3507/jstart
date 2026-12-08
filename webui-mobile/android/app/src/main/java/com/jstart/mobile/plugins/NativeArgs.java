package com.jstart.mobile.plugins;

import java.util.Locale;

/** 插件间共用的参数校验/文件名清洗（纯 Java，便于 JVM 单测）。 */
final class NativeArgs {

    private NativeArgs() {}

    static boolean isHttpUrl(String url) {
        if (url == null) return false;
        String lower = url.toLowerCase(Locale.US);
        return lower.startsWith("http://") || lower.startsWith("https://");
    }

    static String sanitizeFileName(String name, String fallback) {
        String candidate = name == null || name.isEmpty() ? fallback : name;
        candidate = candidate.replaceAll("[^A-Za-z0-9._-]", "_");
        // 去掉开头的点，避免 ../、隐藏文件等路径语义
        candidate = candidate.replaceAll("^\\.+", "");
        if (candidate.isEmpty()) candidate = fallback;
        if (!candidate.toLowerCase(Locale.US).endsWith(".apk")) {
            candidate = candidate + ".apk";
        }
        return candidate;
    }
}
