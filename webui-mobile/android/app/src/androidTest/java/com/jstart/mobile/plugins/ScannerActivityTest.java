package com.jstart.mobile.plugins;

import static org.junit.Assert.assertFalse;

import android.Manifest;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.rule.GrantPermissionRule;
import org.junit.Rule;
import org.junit.Test;
import org.junit.runner.RunWith;

/** 设备冒烟：授予相机权限后 ScannerActivity 能绑定摄像头并保持打开。 */
@RunWith(AndroidJUnit4.class)
public class ScannerActivityTest {

    @Rule
    public GrantPermissionRule cameraPermission = GrantPermissionRule.grant(Manifest.permission.CAMERA);

    @Test
    public void scannerStartsWithAvailableCamera() {
        try (ActivityScenario<ScannerActivity> scenario = ActivityScenario.launch(ScannerActivity.class)) {
            scenario.onActivity(activity -> assertFalse(activity.isFinishing()));
        }
    }
}
