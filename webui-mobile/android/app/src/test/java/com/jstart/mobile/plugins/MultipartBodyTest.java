package com.jstart.mobile.plugins;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import org.junit.Test;

/** MultipartBody 的 JVM 单测：不依赖设备，验证字段/文件/头注入防护。 */
public class MultipartBodyTest {

    @Test
    public void buildsFieldsAndFiles() throws Exception {
        byte[] file = new byte[] { 0, 1, 2, 3, 4 };
        byte[] body = MultipartBody.build(
            "BOUNDARY",
            Arrays.asList(
                MultipartBody.Part.field("tags", "猫,可爱"),
                MultipartBody.Part.file("file", "a.png", "image/png", file)
            )
        );
        String text = new String(body, StandardCharsets.UTF_8);

        assertTrue(text.startsWith("--BOUNDARY\r\n"));
        assertTrue(text.contains("Content-Disposition: form-data; name=\"tags\""));
        assertTrue(text.contains("猫,可爱"));
        assertTrue(text.contains("Content-Disposition: form-data; name=\"file\"; filename=\"a.png\""));
        assertTrue(text.contains("Content-Type: image/png"));
        assertTrue(text.endsWith("--BOUNDARY--\r\n"));
        assertTrue(indexOf(body, file) >= 0);
    }

    @Test
    public void sanitizesHeaderInjection() throws Exception {
        byte[] body = MultipartBody.build(
            "B",
            Arrays.asList(MultipartBody.Part.field("na\r\nme", "v"), MultipartBody.Part.file("f\"", "x\r\ny.png", "text/plain", new byte[] { 1 }))
        );
        String text = new String(body, StandardCharsets.UTF_8);
        assertTrue(!text.contains("na\r\nme"));
        assertTrue(text.contains("name=\"na  me\""));
        assertTrue(text.contains("filename=\"x  y.png\""));
        assertTrue(text.contains("name=\"f'\""));
    }

    @Test
    public void handlesEmptyFileAndValue() throws Exception {
        byte[] body = MultipartBody.build(
            "B",
            Arrays.asList(MultipartBody.Part.field("empty", null), MultipartBody.Part.file("file", null, null, new byte[0]))
        );
        String text = new String(body, StandardCharsets.UTF_8);
        assertTrue(text.contains("name=\"empty\"\r\n\r\n\r\n"));
        assertTrue(text.contains("filename=\"file\""));
        assertEquals(-1, indexOf(body, new byte[] { 9, 9, 9 }));
    }

    private static int indexOf(byte[] haystack, byte[] needle) {
        if (needle.length == 0) return 0;
        outer: for (int i = 0; i <= haystack.length - needle.length; i++) {
            for (int j = 0; j < needle.length; j++) {
                if (haystack[i + j] != needle[j]) continue outer;
            }
            return i;
        }
        return -1;
    }
}
