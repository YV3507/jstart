package com.jstart.mobile.plugins;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.camera.core.Camera;
import androidx.camera.core.CameraSelector;
import androidx.camera.core.ImageAnalysis;
import androidx.camera.core.Preview;
import androidx.camera.lifecycle.ProcessCameraProvider;
import androidx.camera.view.PreviewView;
import androidx.core.content.ContextCompat;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 原生扫码页（CameraX + ZXing）。
 *
 * 只负责“取景 + 解码 + 返回字符串”，不承载业务；服务器地址校验/确认仍在 TS 登录页。
 * 由 {@link JstartNativePlugin#scanQr} 启动，结果通过 Intent EXTRA_RESULT 返回。
 */
public class ScannerActivity extends AppCompatActivity {

    public static final String EXTRA_RESULT = "com.jstart.mobile.extra.SCAN_RESULT";

    private PreviewView previewView;
    private TextView torchButton;
    private ProcessCameraProvider cameraProvider;
    private Camera camera;
    private ExecutorService analysisExecutor;
    private boolean torchOn;
    private boolean delivered;

    private final ActivityResultLauncher<String> cameraPermissionLauncher = registerForActivityResult(
        new ActivityResultContracts.RequestPermission(),
        granted -> {
            if (granted) {
                startCamera();
            } else {
                Toast.makeText(this, "需要相机权限才能扫码", Toast.LENGTH_LONG).show();
                setResult(RESULT_CANCELED);
                finish();
            }
        }
    );

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(Color.BLACK);
        getWindow().setNavigationBarColor(Color.BLACK);
        analysisExecutor = Executors.newSingleThreadExecutor();
        setContentView(buildContentView());

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            startCamera();
        } else {
            cameraPermissionLauncher.launch(Manifest.permission.CAMERA);
        }
    }

    private View buildContentView() {
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);

        previewView = new PreviewView(this);
        previewView.setImplementationMode(PreviewView.ImplementationMode.COMPATIBLE);
        previewView.setScaleType(PreviewView.ScaleType.FILL_CENTER);
        root.addView(previewView, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        root.addView(new ScanOverlayView(this), new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        TextView title = new TextView(this);
        title.setText("扫描二维码");
        title.setTextColor(Color.WHITE);
        title.setTextSize(18f);
        title.setGravity(Gravity.CENTER);
        FrameLayout.LayoutParams titleParams = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        titleParams.gravity = Gravity.TOP;
        titleParams.topMargin = dp(28);
        root.addView(title, titleParams);

        TextView hint = new TextView(this);
        hint.setText("将二维码放入框内，即可自动识别");
        hint.setTextColor(0xCCFFFFFF);
        hint.setTextSize(13f);
        hint.setGravity(Gravity.CENTER);
        FrameLayout.LayoutParams hintParams = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        hintParams.gravity = Gravity.BOTTOM;
        hintParams.bottomMargin = dp(92);
        root.addView(hint, hintParams);

        TextView cancel = new TextView(this);
        cancel.setText("取消");
        cancel.setTextColor(Color.WHITE);
        cancel.setTextSize(15f);
        cancel.setPadding(dp(14), dp(8), dp(14), dp(8));
        cancel.setOnClickListener(v -> {
            setResult(RESULT_CANCELED);
            finish();
        });
        FrameLayout.LayoutParams cancelParams = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        cancelParams.gravity = Gravity.TOP | Gravity.END;
        cancelParams.topMargin = dp(18);
        cancelParams.rightMargin = dp(14);
        root.addView(cancel, cancelParams);

        torchButton = new TextView(this);
        torchButton.setText("打开手电筒");
        torchButton.setTextColor(Color.WHITE);
        torchButton.setTextSize(14f);
        torchButton.setGravity(Gravity.CENTER);
        torchButton.setPadding(dp(22), dp(10), dp(22), dp(10));
        torchButton.setBackground(roundedBackground(0x66000000, 22));
        torchButton.setVisibility(View.GONE);
        torchButton.setOnClickListener(v -> toggleTorch());
        FrameLayout.LayoutParams torchParams = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        torchParams.gravity = Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
        torchParams.bottomMargin = dp(34);
        root.addView(torchButton, torchParams);

        return root;
    }

    private void startCamera() {
        ProcessCameraProvider.getInstance(this).addListener(() -> {
            try {
                ProcessCameraProvider provider = ProcessCameraProvider.getInstance(this).get();
                cameraProvider = provider;

                Preview preview = new Preview.Builder().build();
                preview.setSurfaceProvider(previewView.getSurfaceProvider());

                ImageAnalysis analysis = new ImageAnalysis.Builder()
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build();
                analysis.setAnalyzer(analysisExecutor, new QrAnalyzer(text -> runOnUiThread(() -> handleQrDecoded(text))));

                provider.unbindAll();
                camera = bindCamera(provider, preview, analysis);

                if (camera.getCameraInfo().hasFlashUnit()) {
                    torchButton.setVisibility(View.VISIBLE);
                }
            } catch (Exception error) {
                Toast.makeText(this, "无法启动相机，请检查相机权限", Toast.LENGTH_LONG).show();
                setResult(RESULT_CANCELED);
                finish();
            }
        }, ContextCompat.getMainExecutor(this));
    }

    /**
     * 优先后置；无后置（部分平板/模拟器/外接摄像头）时退前置；再不行选任意可用摄像头。
     * 避免单一 CameraSelector 直接失败导致扫码不可用。
     */
    private Camera bindCamera(ProcessCameraProvider provider, Preview preview, ImageAnalysis analysis) {
        try {
            return provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis);
        } catch (Exception backError) {
            provider.unbindAll();
            try {
                return provider.bindToLifecycle(this, CameraSelector.DEFAULT_FRONT_CAMERA, preview, analysis);
            } catch (Exception frontError) {
                provider.unbindAll();
                return provider.bindToLifecycle(this, new CameraSelector.Builder().build(), preview, analysis);
            }
        }
    }

    private void toggleTorch() {
        if (camera == null || !camera.getCameraInfo().hasFlashUnit()) return;
        torchOn = !torchOn;
        camera.getCameraControl().enableTorch(torchOn);
        torchButton.setText(torchOn ? "关闭手电筒" : "打开手电筒");
    }

    private void handleQrDecoded(String text) {
        if (delivered || isFinishing()) return;
        delivered = true;
        if (cameraProvider != null) {
            cameraProvider.unbindAll();
        }
        Intent data = new Intent();
        data.putExtra(EXTRA_RESULT, text);
        setResult(RESULT_OK, data);
        finish();
    }

    private GradientDrawable roundedBackground(int color, float radiusDp) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(color);
        drawable.setCornerRadius(dp(radiusDp));
        return drawable;
    }

    private int dp(float value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    @Override
    protected void onDestroy() {
        if (cameraProvider != null) {
            cameraProvider.unbindAll();
            cameraProvider = null;
        }
        if (analysisExecutor != null) {
            analysisExecutor.shutdown();
        }
        super.onDestroy();
    }

    /** 半透明遮罩 + 中央取景框 + 四角括号。 */
    private static final class ScanOverlayView extends View {

        private final Paint dimPaint = new Paint();
        private final Paint borderPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint bracketPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF frame = new RectF();

        ScanOverlayView(@NonNull android.content.Context context) {
            super(context);
            dimPaint.setColor(0x99000000);
            borderPaint.setColor(0xFFFFFFFF);
            borderPaint.setStyle(Paint.Style.STROKE);
            borderPaint.setStrokeWidth(dp(2.5f));
            bracketPaint.setColor(0xFFFFFFFF);
            bracketPaint.setStyle(Paint.Style.STROKE);
            bracketPaint.setStrokeWidth(dp(4.5f));
            bracketPaint.setStrokeCap(Paint.Cap.ROUND);
        }

        @Override
        protected void onSizeChanged(int width, int height, int oldWidth, int oldHeight) {
            super.onSizeChanged(width, height, oldWidth, oldHeight);
            float size = Math.min(width, height) * 0.68f;
            float left = (width - size) / 2f;
            float top = (height - size) / 2f - dp(24);
            frame.set(left, top, left + size, top + size);
        }

        @Override
        protected void onDraw(@NonNull Canvas canvas) {
            super.onDraw(canvas);
            // 遮罩：框外四块，框内保持透明以看到预览
            canvas.drawRect(0, 0, getWidth(), frame.top, dimPaint);
            canvas.drawRect(0, frame.bottom, getWidth(), getHeight(), dimPaint);
            canvas.drawRect(0, frame.top, frame.left, frame.bottom, dimPaint);
            canvas.drawRect(frame.right, frame.top, getWidth(), frame.bottom, dimPaint);

            float radius = dp(18);
            canvas.drawRoundRect(frame, radius, radius, borderPaint);

            float length = dp(24);
            float offset = dp(10);
            // 左上
            canvas.drawLine(frame.left + offset, frame.top, frame.left + offset + length, frame.top, bracketPaint);
            canvas.drawLine(frame.left, frame.top + offset, frame.left, frame.top + offset + length, bracketPaint);
            // 右上
            canvas.drawLine(frame.right - offset - length, frame.top, frame.right - offset, frame.top, bracketPaint);
            canvas.drawLine(frame.right, frame.top + offset, frame.right, frame.top + offset + length, bracketPaint);
            // 左下
            canvas.drawLine(frame.left + offset, frame.bottom, frame.left + offset + length, frame.bottom, bracketPaint);
            canvas.drawLine(frame.left, frame.bottom - offset - length, frame.left, frame.bottom - offset, bracketPaint);
            // 右下
            canvas.drawLine(frame.right - offset - length, frame.bottom, frame.right - offset, frame.bottom, bracketPaint);
            canvas.drawLine(frame.right, frame.bottom - offset - length, frame.right, frame.bottom - offset, bracketPaint);
        }

        private float dp(float value) {
            return value * getResources().getDisplayMetrics().density;
        }
    }
}
