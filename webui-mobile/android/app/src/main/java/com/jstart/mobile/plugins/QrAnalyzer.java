package com.jstart.mobile.plugins;

import androidx.annotation.NonNull;
import androidx.camera.core.ImageAnalysis;
import androidx.camera.core.ImageProxy;
import com.google.zxing.BarcodeFormat;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.DecodeHintType;
import com.google.zxing.MultiFormatReader;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.ReaderException;
import com.google.zxing.Result;
import com.google.zxing.common.HybridBinarizer;
import java.nio.ByteBuffer;
import java.util.Collections;
import java.util.EnumMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * CameraX ImageAnalysis 分析器：把 YUV_420_888 的 Y 平面转成 ZXing 亮度源并解码 QR。
 *
 * 只识别 QR（当前唯一用途是服务器地址），避免 1D 条码带来的额外 CPU 开销。
 * 解码在 CameraX 的单线程 executor 上执行；识别成功后通过回调通知 Activity。
 */
final class QrAnalyzer implements ImageAnalysis.Analyzer {

    interface OnQrDecoded {
        void onQrDecoded(String text);
    }

    private final MultiFormatReader reader = new MultiFormatReader();
    private final OnQrDecoded callback;
    private final AtomicBoolean found = new AtomicBoolean(false);
    private volatile boolean decoding;

    QrAnalyzer(OnQrDecoded callback) {
        this.callback = callback;
        Map<DecodeHintType, Object> hints = new EnumMap<>(DecodeHintType.class);
        hints.put(DecodeHintType.POSSIBLE_FORMATS, Collections.singletonList(BarcodeFormat.QR_CODE));
        hints.put(DecodeHintType.CHARACTER_SET, "UTF-8");
        hints.put(DecodeHintType.TRY_HARDER, Boolean.FALSE);
        reader.setHints(hints);
    }

    @Override
    public void analyze(@NonNull ImageProxy image) {
        if (found.get() || decoding) {
            image.close();
            return;
        }
        decoding = true;
        try {
            byte[] luminance = yPlaneToLuminance(image);
            int width = image.getWidth();
            int height = image.getHeight();
            int rotation = image.getImageInfo().getRotationDegrees();

            Rotated rotated = rotate(luminance, width, height, rotation);
            PlanarYUVLuminanceSource source = new PlanarYUVLuminanceSource(
                rotated.data,
                rotated.width,
                rotated.height,
                0,
                0,
                rotated.width,
                rotated.height,
                false
            );
            BinaryBitmap bitmap = new BinaryBitmap(new HybridBinarizer(source));
            Result result = reader.decodeWithState(bitmap);
            if (result != null && result.getText() != null && !result.getText().isEmpty()) {
                if (found.compareAndSet(false, true)) {
                    callback.onQrDecoded(result.getText());
                }
            }
        } catch (ReaderException ignored) {
            // 当前帧没有可识别二维码，继续下一帧
        } catch (Exception ignored) {
            // 某些设备会返回异常 stride/格式；跳过该帧，避免相机线程崩溃
        } finally {
            reader.reset();
            decoding = false;
            image.close();
        }
    }

    /** 复制 Y 平面为紧凑的 width*height 亮度数组（处理 rowStride/pixelStride）。 */
    private static byte[] yPlaneToLuminance(ImageProxy image) {
        ImageProxy.PlaneProxy plane = image.getPlanes()[0];
        ByteBuffer buffer = plane.getBuffer();
        int width = image.getWidth();
        int height = image.getHeight();
        int rowStride = plane.getRowStride();
        int pixelStride = plane.getPixelStride();
        byte[] out = new byte[width * height];
        byte[] row = new byte[rowStride];

        for (int y = 0; y < height; y++) {
            int offset = y * rowStride;
            if (offset >= buffer.limit()) break;
            buffer.position(offset);
            int len = Math.min(rowStride, buffer.remaining());
            buffer.get(row, 0, len);
            int base = y * width;
            for (int x = 0; x < width; x++) {
                int index = x * pixelStride;
                out[base + x] = index < len ? row[index] : 0;
            }
        }
        return out;
    }

    private static Rotated rotate(byte[] src, int width, int height, int degrees) {
        int normalized = ((degrees % 360) + 360) % 360;
        if (normalized == 0) {
            return new Rotated(src, width, height);
        }
        byte[] out = new byte[src.length];
        switch (normalized) {
            case 90:
                for (int y = 0; y < height; y++) {
                    for (int x = 0; x < width; x++) {
                        out[x * height + (height - 1 - y)] = src[y * width + x];
                    }
                }
                return new Rotated(out, height, width);
            case 180:
                for (int y = 0; y < height; y++) {
                    for (int x = 0; x < width; x++) {
                        out[(height - 1 - y) * width + (width - 1 - x)] = src[y * width + x];
                    }
                }
                return new Rotated(out, width, height);
            case 270:
                for (int y = 0; y < height; y++) {
                    for (int x = 0; x < width; x++) {
                        out[(width - 1 - x) * height + y] = src[y * width + x];
                    }
                }
                return new Rotated(out, height, width);
            default:
                return new Rotated(src, width, height);
        }
    }

    private static final class Rotated {

        final byte[] data;
        final int width;
        final int height;

        Rotated(byte[] data, int width, int height) {
            this.data = data;
            this.width = width;
            this.height = height;
        }
    }
}
