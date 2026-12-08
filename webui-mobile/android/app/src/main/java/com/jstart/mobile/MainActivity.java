package com.jstart.mobile;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;
import com.jstart.mobile.plugins.JstartHttpPlugin;
import com.jstart.mobile.plugins.JstartNativePlugin;
import com.jstart.mobile.plugins.JstartSecureStorePlugin;

public class MainActivity extends BridgeActivity {

    @Override
    public void onCreate(Bundle savedInstanceState) {
        // 本地 Java 能力插件必须在 Bridge 创建前注册（BridgeActivity.onCreate 会消费 builder）
        registerPlugin(JstartNativePlugin.class);
        registerPlugin(JstartHttpPlugin.class);
        registerPlugin(JstartSecureStorePlugin.class);
        super.onCreate(savedInstanceState);
    }
}
