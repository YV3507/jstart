package com.jstart.mobile.plugins;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class NativeArgsTest {

    @Test
    public void acceptsOnlyHttpUrls() {
        assertTrue(NativeArgs.isHttpUrl("http://192.168.1.10:8080"));
        assertTrue(NativeArgs.isHttpUrl("HTTPS://example.com/webui/api"));
        assertFalse(NativeArgs.isHttpUrl("ftp://example.com"));
        assertFalse(NativeArgs.isHttpUrl("javascript:alert(1)"));
        assertFalse(NativeArgs.isHttpUrl("file:///data/local/tmp/a.apk"));
        assertFalse(NativeArgs.isHttpUrl(null));
    }

    @Test
    public void sanitizesApkFileName() {
        assertEquals("jstart-update.apk", NativeArgs.sanitizeFileName("jstart-update.apk", "fallback.apk"));
        assertEquals("_a_b.apk", NativeArgs.sanitizeFileName("../a/b", "fallback.apk"));
        assertEquals("update.apk", NativeArgs.sanitizeFileName("update", "fallback.apk"));
        assertEquals("fallback.apk", NativeArgs.sanitizeFileName("", "fallback.apk"));
        assertEquals("x_y.apk", NativeArgs.sanitizeFileName("x\ny", "fallback.apk"));
    }
}
