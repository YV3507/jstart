package com.jstart.mobile.plugins;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.zip.GZIPOutputStream;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;

/** NativeHttpClient 的 JVM 单测：本地 ServerSocket 提供最小 HTTP 服务。 */
public class NativeHttpClientTest {

    private ServerSocket server;
    private Thread serverThread;
    private volatile boolean running;

    @Before
    public void startServer() throws Exception {
        server = new ServerSocket(0, 20, InetAddress.getByName("127.0.0.1"));
        running = true;
        serverThread = new Thread(this::acceptLoop, "test-http-server");
        serverThread.setDaemon(true);
        serverThread.start();
    }

    @After
    public void stopServer() throws Exception {
        running = false;
        server.close();
    }

    @Test
    public void getsJson() throws Exception {
        NativeHttpClient.Request request = new NativeHttpClient.Request();
        request.url = baseUrl() + "/json";
        NativeHttpClient.Response response = NativeHttpClient.execute(request);
        assertEquals(200, response.status);
        assertTrue(new String(response.body, StandardCharsets.UTF_8).contains("\"ok\":true"));
    }

    @Test
    public void postsBodyAndHeaders() throws Exception {
        NativeHttpClient.Request request = new NativeHttpClient.Request();
        request.url = baseUrl() + "/echo";
        request.method = "POST";
        request.headers.put("Content-Type", "application/json");
        request.headers.put("X-Test", "yes");
        request.body = "{\"hello\":\"world\"}".getBytes(StandardCharsets.UTF_8);

        NativeHttpClient.Response response = NativeHttpClient.execute(request);
        String text = new String(response.body, StandardCharsets.UTF_8);
        assertEquals(200, response.status);
        assertTrue(text.contains("\"method\":\"POST\""));
        assertTrue(text.contains("hello"));
        assertTrue(text.contains("\"x-test\":\"yes\""));
    }

    @Test
    public void returnsErrorBodyAndStatus() throws Exception {
        NativeHttpClient.Request request = new NativeHttpClient.Request();
        request.url = baseUrl() + "/error";
        NativeHttpClient.Response response = NativeHttpClient.execute(request);
        assertEquals(401, response.status);
        assertTrue(new String(response.body, StandardCharsets.UTF_8).contains("nope"));
    }

    @Test
    public void decompressesGzip() throws Exception {
        NativeHttpClient.Request request = new NativeHttpClient.Request();
        request.url = baseUrl() + "/gzip";
        NativeHttpClient.Response response = NativeHttpClient.execute(request);
        assertEquals(200, response.status);
        assertTrue(new String(response.body, StandardCharsets.UTF_8).contains("\"gzip\":true"));
    }

    @Test
    public void rejectsNonHttpUrl() {
        NativeHttpClient.Request request = new NativeHttpClient.Request();
        request.url = "file:///tmp/a";
        try {
            NativeHttpClient.execute(request);
            fail("expected IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            // expected
        } catch (IOException unexpected) {
            fail("unexpected IOException: " + unexpected);
        }
    }

    private String baseUrl() {
        return "http://127.0.0.1:" + server.getLocalPort();
    }

    private void acceptLoop() {
        while (running) {
            try (Socket socket = server.accept()) {
                handle(socket);
            } catch (IOException ignored) {
                if (running) {
                    // 测试服务器关闭/连接中断；继续 accept 或退出
                }
            }
        }
    }

    private void handle(Socket socket) throws IOException {
        InputStream in = socket.getInputStream();
        String requestLine = readLine(in);
        if (requestLine == null || requestLine.isEmpty()) return;
        String[] parts = requestLine.split(" ");
        String method = parts.length > 0 ? parts[0] : "GET";
        String path = parts.length > 1 ? parts[1] : "/";

        Map<String, String> headers = new HashMap<>();
        String line;
        while ((line = readLine(in)) != null && !line.isEmpty()) {
            int colon = line.indexOf(':');
            if (colon > 0) {
                headers.put(line.substring(0, colon).trim().toLowerCase(Locale.US), line.substring(colon + 1).trim());
            }
        }
        int length = 0;
        try {
            length = Integer.parseInt(headers.getOrDefault("content-length", "0"));
        } catch (NumberFormatException ignored) {
            // 无 body
        }
        byte[] body = new byte[length];
        int offset = 0;
        while (offset < length) {
            int read = in.read(body, offset, length - offset);
            if (read == -1) break;
            offset += read;
        }

        OutputStream out = socket.getOutputStream();
        if (path.startsWith("/json")) {
            write(out, 200, "application/json", "{\"ok\":true}".getBytes(StandardCharsets.UTF_8), null);
        } else if (path.startsWith("/echo")) {
            String echo =
                "{\"method\":\"" +
                method +
                "\",\"body\":\"" +
                new String(body, StandardCharsets.UTF_8).replace("\"", "'") +
                "\",\"x-test\":\"" +
                headers.getOrDefault("x-test", "") +
                "\"}";
            write(out, 200, "application/json", echo.getBytes(StandardCharsets.UTF_8), null);
        } else if (path.startsWith("/error")) {
            write(out, 401, "application/json", "{\"detail\":\"nope\"}".getBytes(StandardCharsets.UTF_8), null);
        } else if (path.startsWith("/gzip")) {
            ByteArrayOutputStream buffer = new ByteArrayOutputStream();
            try (GZIPOutputStream gzip = new GZIPOutputStream(buffer)) {
                gzip.write("{\"gzip\":true}".getBytes(StandardCharsets.UTF_8));
            }
            write(out, 200, "application/json", buffer.toByteArray(), "gzip");
        } else {
            write(out, 404, "text/plain", "not found".getBytes(StandardCharsets.UTF_8), null);
        }
    }

    private static void write(OutputStream out, int status, String contentType, byte[] body, String encoding) throws IOException {
        StringBuilder head = new StringBuilder();
        head.append("HTTP/1.1 ").append(status).append(" Test\r\n");
        head.append("Content-Type: ").append(contentType).append("\r\n");
        head.append("Content-Length: ").append(body.length).append("\r\n");
        head.append("Connection: close\r\n");
        if (encoding != null) head.append("Content-Encoding: ").append(encoding).append("\r\n");
        head.append("\r\n");
        out.write(head.toString().getBytes(StandardCharsets.UTF_8));
        out.write(body);
        out.flush();
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        int value;
        while ((value = in.read()) != -1) {
            if (value == '\r') {
                int next = in.read();
                if (next != '\n' && next != -1) buffer.write(next);
                break;
            }
            if (value == '\n') break;
            buffer.write(value);
        }
        if (value == -1 && buffer.size() == 0) return null;
        return buffer.toString(StandardCharsets.UTF_8.name());
    }
}
