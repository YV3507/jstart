package com.jstart.mobile.plugins;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.KeyStore;
import java.security.SecureRandom;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.zip.GZIPInputStream;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManagerFactory;

/**
 * 纯 Java HTTP 传输层（无 Android 依赖，便于 JVM 单测）。
 *
 * 只负责把 Request 发出去并返回 status/headers/body；multipart 编码由 MultipartBody 负责，
 * 插件层只做 JSObject ↔ Request/Response 的转换。
 */
final class NativeHttpClient {

    private NativeHttpClient() {}

    static final class Request {

        String url;
        String method = "GET";
        final Map<String, String> headers = new LinkedHashMap<>();
        byte[] body;
        int timeoutMs = 15000;
        String caPem;
    }

    static final class Response {

        int status;
        Map<String, String> headers = new LinkedHashMap<>();
        byte[] body = new byte[0];
    }

    static Response execute(Request request) throws IOException {
        if (request == null || !NativeArgs.isHttpUrl(request.url)) {
            throw new IllegalArgumentException("仅允许 http/https URL");
        }

        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(request.url).openConnection();
            int timeout = request.timeoutMs <= 0 ? 15000 : request.timeoutMs;
            connection.setConnectTimeout(timeout);
            connection.setReadTimeout(timeout);
            connection.setRequestMethod(request.method == null ? "GET" : request.method.toUpperCase(Locale.US));
            connection.setInstanceFollowRedirects(true);

            if (request.caPem != null && !request.caPem.trim().isEmpty() && connection instanceof HttpsURLConnection) {
                try {
                    SSLSocketFactory factory = buildSslSocketFactory(request.caPem);
                    ((HttpsURLConnection) connection).setSSLSocketFactory(factory);
                } catch (Exception error) {
                    throw new IOException("CA 证书解析失败", error);
                }
            }

            for (Map.Entry<String, String> header : request.headers.entrySet()) {
                if (header.getKey() != null && header.getValue() != null) {
                    connection.setRequestProperty(header.getKey(), header.getValue());
                }
            }

            boolean hasBody = request.body != null && !"GET".equalsIgnoreCase(request.method) && !"HEAD".equalsIgnoreCase(request.method);
            if (hasBody) {
                connection.setDoOutput(true);
                connection.setFixedLengthStreamingMode(request.body.length);
                try (OutputStream out = connection.getOutputStream()) {
                    out.write(request.body);
                }
            }

            Response response = new Response();
            response.status = connection.getResponseCode();
            InputStream stream = response.status >= 400 ? connection.getErrorStream() : connection.getInputStream();
            String encoding = connection.getContentEncoding();
            if (stream != null && encoding != null && encoding.toLowerCase(Locale.US).contains("gzip")) {
                stream = new GZIPInputStream(stream);
            }
            response.body = readAll(stream);
            response.headers = readHeaders(connection);
            return response;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static Map<String, String> readHeaders(HttpURLConnection connection) {
        Map<String, String> headers = new LinkedHashMap<>();
        for (Map.Entry<String, List<String>> entry : connection.getHeaderFields().entrySet()) {
            if (entry.getKey() == null || entry.getValue() == null) continue;
            headers.put(entry.getKey(), String.join(", ", entry.getValue()));
        }
        return headers;
    }

    private static byte[] readAll(InputStream stream) throws IOException {
        if (stream == null) return new byte[0];
        try (InputStream input = stream; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) != -1) {
                out.write(buffer, 0, read);
            }
            return out.toByteArray();
        }
    }

    private static SSLSocketFactory buildSslSocketFactory(String caPem) throws Exception {
        CertificateFactory factory = CertificateFactory.getInstance("X.509");
        Collection<? extends Certificate> certificates = factory.generateCertificates(
            new ByteArrayInputStream(caPem.getBytes(java.nio.charset.StandardCharsets.UTF_8))
        );
        if (certificates.isEmpty()) {
            throw new IllegalArgumentException("CA 证书为空");
        }
        KeyStore keyStore = KeyStore.getInstance(KeyStore.getDefaultType());
        keyStore.load(null, null);
        int index = 0;
        for (Certificate certificate : certificates) {
            keyStore.setCertificateEntry("jstart-ca-" + index++, certificate);
        }
        TrustManagerFactory trustManagerFactory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        trustManagerFactory.init(keyStore);
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(null, trustManagerFactory.getTrustManagers(), new SecureRandom());
        return context.getSocketFactory();
    }
}
