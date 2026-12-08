package com.jstart.mobile.plugins;

import android.util.Base64;
import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

/**
 * 原生 HTTP 能力（方案 A）：JSON / 文本 / 二进制 / multipart，支持按请求指定 CA。
 *
 * 传输实现拆到 {@link NativeHttpClient}（纯 Java，可 JVM 单测）；本类只做
 * JSObject ↔ Request/Response 转换与线程调度。
 */
@CapacitorPlugin(name = "JstartHttp")
public class JstartHttpPlugin extends Plugin {

    private final ExecutorService executor = Executors.newCachedThreadPool();

    @PluginMethod
    public void request(PluginCall call) {
        String url = call.getString("url");
        if (!NativeArgs.isHttpUrl(url)) {
            call.reject("仅允许 http/https URL", "E_INVALID_URL");
            return;
        }
        executor.execute(() -> {
            try {
                NativeHttpClient.Request request = buildRequest(call, url);
                NativeHttpClient.Response response = NativeHttpClient.execute(request);

                JSObject result = new JSObject();
                result.put("status", response.status);
                result.put("headers", toJsObject(response.headers));

                String responseType = call.getString("responseType", "text");
                if ("blob".equalsIgnoreCase(responseType)) {
                    result.put("data", Base64.encodeToString(response.body, Base64.NO_WRAP));
                    result.put("base64", true);
                } else {
                    result.put("data", new String(response.body, StandardCharsets.UTF_8));
                    result.put("base64", false);
                }
                call.resolve(result);
            } catch (Exception error) {
                call.reject(
                    error.getMessage() == null ? "网络请求失败" : error.getMessage(),
                    "E_NETWORK",
                    error
                );
            }
        });
    }

    private NativeHttpClient.Request buildRequest(PluginCall call, String url) throws Exception {
        NativeHttpClient.Request request = new NativeHttpClient.Request();
        request.url = url;
        request.method = call.getString("method", "GET");
        Integer timeoutMs = call.getInt("timeoutMs", 15000);
        request.timeoutMs = timeoutMs == null ? 15000 : timeoutMs;
        request.caPem = call.getString("caPem");

        JSObject headers = call.getObject("headers");
        if (headers != null) {
            java.util.Iterator<String> keys = headers.keys();
            while (keys.hasNext()) {
                String key = keys.next();
                Object value = headers.opt(key);
                if (value != null) request.headers.put(key, String.valueOf(value));
            }
        }

        JSArray parts = call.getArray("parts");
        String bodyBase64 = call.getString("bodyBase64");
        Object bodyValue = call.getData().opt("body");

        if (parts != null && parts.length() > 0) {
            String boundary = "----Jstart" + UUID.randomUUID().toString().replace("-", "");
            request.body = buildMultipart(boundary, parts);
            request.headers.put("Content-Type", "multipart/form-data; boundary=" + boundary);
        } else if (bodyBase64 != null && !bodyBase64.isEmpty()) {
            request.body = Base64.decode(bodyBase64, Base64.DEFAULT);
        } else if (bodyValue != null) {
            request.body = String.valueOf(bodyValue).getBytes(StandardCharsets.UTF_8);
        }
        return request;
    }

    private byte[] buildMultipart(String boundary, JSArray parts) throws Exception {
        List<MultipartBody.Part> result = new ArrayList<>();
        for (int i = 0; i < parts.length(); i++) {
            JSONObject part = parts.getJSONObject(i);
            String name = part.optString("name", "file");
            if (part.has("base64")) {
                String base64 = part.optString("base64", "");
                result.add(
                    MultipartBody.Part.file(
                        name,
                        part.optString("fileName", "file"),
                        part.optString("mime", "application/octet-stream"),
                        Base64.decode(base64, Base64.DEFAULT)
                    )
                );
            } else {
                result.add(MultipartBody.Part.field(name, part.optString("value", "")));
            }
        }
        return MultipartBody.build(boundary, result);
    }

    private static JSObject toJsObject(Map<String, String> headers) {
        JSObject result = new JSObject();
        for (Map.Entry<String, String> entry : headers.entrySet()) {
            result.put(entry.getKey(), entry.getValue());
        }
        return result;
    }

    @Override
    protected void handleOnDestroy() {
        executor.shutdownNow();
        super.handleOnDestroy();
    }
}
