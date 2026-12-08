package com.jstart.mobile.plugins;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;
import static org.junit.Assume.assumeTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.util.Comparator;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLServerSocket;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;

/**
 * 自签 HTTPS 的 CA 路径测试：用 JDK keytool 现场生成证书，启动本地 SSL 服务。
 *
 * 目的：验证 NativeHttpClient 在传入 caPem 时只信任该证书，未传入时拒绝自签证书。
 */
public class NativeHttpClientTlsTest {

    private static final char[] PASSWORD = "changeit".toCharArray();

    private Path tempDir;
    private SSLServerSocket server;
    private Thread serverThread;
    private volatile boolean running;
    private String certPem;

    @Before
    public void setUp() throws Exception {
        Path keytool = findKeytool();
        assumeTrue("keytool not found, skip TLS test", keytool != null);

        tempDir = Files.createTempDirectory("jstart-tls-test");
        Path keystore = tempDir.resolve("test.p12");
        Path certFile = tempDir.resolve("cert.pem");

        run(
            keytool,
            "-genkeypair",
            "-alias",
            "jstart-test",
            "-keyalg",
            "RSA",
            "-keysize",
            "2048",
            "-validity",
            "1",
            "-dname",
            "CN=127.0.0.1",
            "-ext",
            "SAN=ip:127.0.0.1",
            "-keystore",
            keystore.toString(),
            "-storetype",
            "PKCS12",
            "-storepass",
            new String(PASSWORD),
            "-keypass",
            new String(PASSWORD),
            "-noprompt"
        );
        run(
            keytool,
            "-exportcert",
            "-rfc",
            "-alias",
            "jstart-test",
            "-keystore",
            keystore.toString(),
            "-storepass",
            new String(PASSWORD),
            "-file",
            certFile.toString()
        );
        certPem = new String(Files.readAllBytes(certFile), StandardCharsets.UTF_8);

        KeyStore keyStore = KeyStore.getInstance("PKCS12");
        try (InputStream in = Files.newInputStream(keystore)) {
            keyStore.load(in, PASSWORD);
        }
        KeyManagerFactory keyManagerFactory = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        keyManagerFactory.init(keyStore, PASSWORD);
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(keyManagerFactory.getKeyManagers(), null, null);

        server = (SSLServerSocket) context.getServerSocketFactory().createServerSocket(
            0,
            20,
            InetAddress.getByName("127.0.0.1")
        );
        running = true;
        serverThread = new Thread(this::acceptLoop, "test-tls-server");
        serverThread.setDaemon(true);
        serverThread.start();
    }

    @After
    public void tearDown() throws Exception {
        running = false;
        if (server != null) server.close();
        if (tempDir != null && Files.exists(tempDir)) {
            try (var paths = Files.walk(tempDir)) {
                paths.sorted(Comparator.reverseOrder()).forEach(path -> {
                    try {
                        Files.deleteIfExists(path);
                    } catch (IOException ignored) {
                        // best effort
                    }
                });
            }
        }
    }

    @Test
    public void trustsConfiguredCa() throws Exception {
        NativeHttpClient.Request request = new NativeHttpClient.Request();
        request.url = "https://127.0.0.1:" + server.getLocalPort() + "/json";
        request.caPem = certPem;
        NativeHttpClient.Response response = NativeHttpClient.execute(request);
        assertEquals(200, response.status);
        assertTrue(new String(response.body, StandardCharsets.UTF_8).contains("\"ok\":true"));
    }

    @Test
    public void rejectsSelfSignedWithoutCa() throws Exception {
        NativeHttpClient.Request request = new NativeHttpClient.Request();
        request.url = "https://127.0.0.1:" + server.getLocalPort() + "/json";
        try {
            NativeHttpClient.execute(request);
            fail("expected SSL failure without caPem");
        } catch (IOException expected) {
            // 自签证书不在系统信任链中
        }
    }

    private void acceptLoop() {
        while (running) {
            try (Socket socket = server.accept()) {
                handle(socket);
            } catch (IOException ignored) {
                // 关闭/握手失败时继续或退出
            }
        }
    }

    private void handle(Socket socket) throws IOException {
        InputStream in = socket.getInputStream();
        String requestLine = readLine(in);
        if (requestLine == null || requestLine.isEmpty()) return;
        String line;
        while ((line = readLine(in)) != null && !line.isEmpty()) {
            // 忽略请求头
        }
        byte[] body = "{\"ok\":true}".getBytes(StandardCharsets.UTF_8);
        OutputStream out = socket.getOutputStream();
        String head =
            "HTTP/1.1 200 OK\r\n" +
            "Content-Type: application/json\r\n" +
            "Content-Length: " +
            body.length +
            "\r\n" +
            "Connection: close\r\n\r\n";
        out.write(head.getBytes(StandardCharsets.UTF_8));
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

    private static Path findKeytool() {
        String executable = System.getProperty("os.name", "").toLowerCase().contains("win") ? "keytool.exe" : "keytool";
        Path candidate = Path.of(System.getProperty("java.home"), "bin", executable);
        return Files.isExecutable(candidate) ? candidate : null;
    }

    private static void run(Path executable, String... args) throws Exception {
        String[] command = new String[args.length + 1];
        command[0] = executable.toString();
        System.arraycopy(args, 0, command, 1, args.length);
        Process process = new ProcessBuilder(command).redirectErrorStream(true).start();
        String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        int exit = process.waitFor();
        assertEquals("keytool failed: " + output, 0, exit);
    }
}
