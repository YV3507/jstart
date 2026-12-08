package com.jstart.mobile.plugins;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.List;

/**
 * 最小 multipart/form-data 编码器（纯 Java，便于 JVM 单测）。
 *
 * 只负责按 RFC 7578 拼接字段与文件，不处理网络；由 JstartHttpPlugin 调用。
 * 该实现避免依赖 OkHttp，同时保留流式写入 ByteArrayOutputStream 的可控性。
 */
final class MultipartBody {

    private MultipartBody() {}

    static final class Part {

        final String name;
        final String value;
        final String fileName;
        final String contentType;
        final byte[] data;

        private Part(String name, String value, String fileName, String contentType, byte[] data) {
            this.name = name;
            this.value = value;
            this.fileName = fileName;
            this.contentType = contentType;
            this.data = data;
        }

        static Part field(String name, String value) {
            return new Part(name, value == null ? "" : value, null, null, null);
        }

        static Part file(String name, String fileName, String contentType, byte[] data) {
            return new Part(name, null, fileName, contentType, data);
        }
    }

    static byte[] build(String boundary, List<Part> parts) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (Part part : parts) {
            out.write(("--" + boundary + "\r\n").getBytes(StandardCharsets.UTF_8));
            if (part.data != null) {
                out.write(
                    (
                        "Content-Disposition: form-data; name=\"" +
                        safe(part.name) +
                        "\"; filename=\"" +
                        safe(part.fileName == null ? "file" : part.fileName) +
                        "\"\r\n"
                    ).getBytes(StandardCharsets.UTF_8)
                );
                out.write(
                    ("Content-Type: " + (part.contentType == null ? "application/octet-stream" : safe(part.contentType)) + "\r\n\r\n").getBytes(
                        StandardCharsets.UTF_8
                    )
                );
                out.write(part.data);
            } else {
                out.write(
                    ("Content-Disposition: form-data; name=\"" + safe(part.name) + "\"\r\n\r\n").getBytes(StandardCharsets.UTF_8)
                );
                out.write((part.value == null ? "" : part.value).getBytes(StandardCharsets.UTF_8));
            }
            out.write("\r\n".getBytes(StandardCharsets.UTF_8));
        }
        out.write(("--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8));
        return out.toByteArray();
    }

    /** 防止字段名/文件名中的 CR/LF/引号破坏 multipart 头。 */
    private static String safe(String value) {
        if (value == null) return "";
        return value.replace("\r", " ").replace("\n", " ").replace("\"", "'");
    }
}
