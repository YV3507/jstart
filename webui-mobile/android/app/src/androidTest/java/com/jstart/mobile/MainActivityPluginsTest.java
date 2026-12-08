package com.jstart.mobile;

import static org.junit.Assert.assertNotNull;

import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import org.junit.Test;
import org.junit.runner.RunWith;

/** 设备冒烟：MainActivity 能启动，三个本地 Java 插件在 Bridge 中完成注册。 */
@RunWith(AndroidJUnit4.class)
public class MainActivityPluginsTest {

    @Test
    public void localPluginsAreRegistered() {
        try (ActivityScenario<MainActivity> scenario = ActivityScenario.launch(MainActivity.class)) {
            scenario.onActivity(activity -> {
                assertNotNull(activity.getBridge());
                assertNotNull(activity.getBridge().getPlugin("JstartNative"));
                assertNotNull(activity.getBridge().getPlugin("JstartHttp"));
                assertNotNull(activity.getBridge().getPlugin("JstartSecureStore"));
            });
        }
    }
}
