// webui-mobile/src/components/ScanQrModal.tsx
/**
 * 二维码扫码弹窗（Phase 5 ③）
 * - getUserMedia 调用后置摄像头，jsQR 逐帧解码
 * - 识别成功回调扫码内容；关闭时停止摄像头
 * - 摄像头运行时权限由 Capacitor WebChromeClient 自动申请（需 Manifest 声明 CAMERA）
 */

import React, { useEffect, useRef } from 'react';
import { Popup, Button, Toast } from 'antd-mobile';
import jsQR from 'jsqr';

interface ScanQrModalProps {
  visible: boolean;
  onClose: () => void;
  onResult: (text: string) => void;
}

const ScanQrModal: React.FC<ScanQrModalProps> = ({ visible, onClose, onResult }) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const rafRef = useRef<number>(0);
  const onResultRef = useRef(onResult);
  onResultRef.current = onResult;

  useEffect(() => {
    if (!visible) return;
    let disposed = false;

    const stopStream = () => {
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    };

    const scanLoop = (video: HTMLVideoElement) => {
      const canvas = document.createElement('canvas');
      const ctx = canvas.getContext('2d');
      if (!ctx) {
        // 无法获取 2D 上下文 → 停止摄像头，避免相机开启但无法解码
        stopStream();
        return;
      }
      const step = () => {
        if (disposed) return;
        if (video.readyState === video.HAVE_ENOUGH_DATA) {
          canvas.width = video.videoWidth;
          canvas.height = video.videoHeight;
          ctx.drawImage(video, 0, 0);
          const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
          const code = jsQR(imageData.data, imageData.width, imageData.height, {
            inversionAttempts: 'dontInvert',
          });
          if (code && code.data) {
            onResultRef.current(code.data);
            return;
          }
        }
        rafRef.current = requestAnimationFrame(step);
      };
      rafRef.current = requestAnimationFrame(step);
    };

    (async () => {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: 'environment' },
          audio: false,
        });
        if (disposed) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        streamRef.current = stream;
        const video = videoRef.current;
        if (!video) {
          // 弹窗已卸载 → 立即停止摄像头，避免流泄漏
          stream.getTracks().forEach((t) => t.stop());
          streamRef.current = null;
          return;
        }
        video.srcObject = stream;
        await video.play();
        scanLoop(video);
      } catch {
        // 用户已关闭弹窗时不再提示，避免无意义 Toast
        if (disposed) return;
        Toast.show('无法访问摄像头，请检查相机权限');
      }
    })();

    return () => {
      disposed = true;
      cancelAnimationFrame(rafRef.current);
      stopStream();
    };
  }, [visible]);

  return (
    <Popup visible={visible} onMaskClick={onClose} position="bottom" bodyStyle={{ background: '#111' }}>
      <div style={{ padding: 16, textAlign: 'center' }}>
        <div style={{ color: '#fff', fontSize: 14, marginBottom: 12 }}>
          将二维码对准取景框
        </div>
        <video
          ref={videoRef}
          playsInline
          muted
          style={{
            width: '100%',
            height: 300,
            objectFit: 'cover',
            borderRadius: 12,
            background: '#000',
          }}
        />
        <Button block color="default" onClick={onClose} style={{ marginTop: 12 }}>
          取消
        </Button>
      </div>
    </Popup>
  );
};

export default ScanQrModal;
