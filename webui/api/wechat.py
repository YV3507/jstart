# webui/api/wechat.py
"""
微信桥接管理 API

提供微信适配器的登录状态查询（含心跳健康度、用户统计）、
断开/重连控制、强制重新登录和二维码查询功能。

依赖 ServiceRegistry 中的 WECHAT 服务（由 init_modules 按需注册）。
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException

from adapters.wechat.event import compute_fake_qq
from base.service_registry import Services
from utils.infra.logger import logger
from utils.state import bg_tasks

from .auth import verify_admin

router = APIRouter()

# 串行化 disconnect/reconnect/relogin 操作：防止并发触发时 ensure_stopped 与
# create_task(start()) 交错执行，导致多个 start() 任务互相覆盖适配器状态
_wechat_op_lock = asyncio.Lock()


def _get_wechat_adapter():
    """获取微信适配器，若未注册则抛出 503。"""
    adapter = Services.wechat()
    if adapter is None:
        raise HTTPException(status_code=503, detail="WeChat bridge not enabled")
    return adapter


# =============================================================================
# 状态查询
# =============================================================================


@router.get("/status")
async def get_wechat_status(_=Depends(verify_admin)) -> dict:
    """查询微信桥接完整运行状态。

    返回 SDK 连接状态、登录态、心跳健康度、用户统计数据等。
    """
    adapter = _get_wechat_adapter()
    return adapter.status


# =============================================================================
# 断开连接
# =============================================================================


@router.post("/disconnect")
async def disconnect_wechat(_=Depends(verify_admin)) -> dict:
    """断开微信桥接连接。

    停止 SDK 长轮询和心跳任务，适配器实例保留，可随时重连。
    """
    adapter = _get_wechat_adapter()
    if not adapter._bot:
        raise HTTPException(status_code=400, detail="WeChat not connected")
    async with _wechat_op_lock:
        try:
            await adapter.ensure_stopped()
            logger.info("微信桥接已通过 WebUI 断开")
            return {"message": "WeChat bridge disconnected", "logged_in": False}
        except Exception as e:
            logger.error(f"微信桥接断开失败: {e}")
            raise HTTPException(status_code=500, detail=f"Disconnect failed: {e}") from None


# =============================================================================
# 重新连接（保留凭证）
# =============================================================================


@router.post("/reconnect")
async def reconnect_wechat(_=Depends(verify_admin)) -> dict:
    """重新连接微信桥接。

    完全停止后重新调用 start()。若 account.json 凭证有效则自动恢复登录，
    否则在服务端控制台输出二维码等待扫码。
    """
    adapter = _get_wechat_adapter()
    async with _wechat_op_lock:
        try:
            await adapter.ensure_stopped()
            _reconnect_task = asyncio.create_task(adapter.start())

            def _log_reconnect_error(exc: BaseException) -> None:
                logger.error(f"微信后台任务异常: {exc}")

            # 持有强引用防 GC 取消（长任务；done 时自动清理）
            bg_tasks.track(_reconnect_task, on_error=_log_reconnect_error)
            logger.info("微信桥接重新连接任务已提交")
            return {"message": "WeChat bridge reconnection started", "logged_in": False}
        except Exception as e:
            logger.error(f"微信桥接重连失败: {e}")
            raise HTTPException(status_code=500, detail=f"Reconnect failed: {e}") from None


# =============================================================================
# 强制重新登录（清除凭证 + 二维码）
# =============================================================================


@router.post("/relogin")
async def relogin_wechat(_=Depends(verify_admin)) -> dict:
    """强制重新登录微信。

    清除 SDK 凭证文件（~/.wechatbot/credentials.json）后启动全新登录流程，
    等待二维码 URL 或登录错误就绪后一并返回。
    """
    adapter = _get_wechat_adapter()
    async with _wechat_op_lock:
        try:
            await adapter.ensure_stopped()
            cleared = await adapter.clear_credentials()
            adapter._logged_in = False
            adapter._login_error = None

            # 在后台启动登录
            task = asyncio.create_task(adapter.start())

            def _log_relogin_error(exc: BaseException) -> None:
                logger.error(f"微信后台任务异常: {exc}")

            bg_tasks.track(task, on_error=_log_relogin_error)

            # 等待二维码 URL、登录完成或登录失败（最多 60 秒）
            qr_url = None
            login_error = None
            for _ in range(120):
                await asyncio.sleep(0.5)
                if adapter._latest_qr_url:
                    qr_url = adapter._latest_qr_url
                    break
                if adapter._logged_in:
                    break
                if adapter._login_error:
                    login_error = adapter._login_error
                    break

            if login_error:
                logger.warning(f"微信桥接重新登录失败: {login_error}")
                return {
                    "success": False,
                    "message": f"WeChat login failed: {login_error}",
                    "logged_in": False,
                    "qr_available": False,
                    "qr_url": None,
                    "cred_path": str(adapter._cred_path),
                    "cred_deleted": cleared,
                    "login_error": login_error,
                }

            logger.info(
                f"微信桥接强制重新登录: "
                f"凭证清除={'成功' if cleared else '无文件'}, "
                f"登录状态={adapter._logged_in}, "
                f"二维码={'就绪' if qr_url else '无'}"
            )
            return {
                "success": True,
                "message": "WeChat bridge re-login, QR code ready"
                           if qr_url
                           else "WeChat bridge re-login started, no QR URL yet",
                "logged_in": adapter._logged_in,
                "qr_available": qr_url is not None,
                "qr_url": qr_url,
                "cred_path": str(adapter._cred_path),
                "cred_deleted": cleared,
                "login_error": None,
            }
        except Exception as e:
            logger.error(f"微信桥接强制重新登录失败: {e}")
            raise HTTPException(status_code=500, detail=f"Re-login failed: {e}") from None


# =============================================================================
# 计算伪 QQ 号
# =============================================================================


@router.post("/calc-fake-qq")
async def calc_fake_qq(wx_user_id: str, qq_base: int = 800000000, _=Depends(verify_admin)) -> dict:
    """根据微信用户 ID 计算伪 QQ 号。

    纯计算，不读写缓存，结果与适配器内部完全一致。
    微信用户在 WebUI 输入自己的 wx_user_id 即可预览 fake_qq，
    无需发消息后查日志。

    算法：fake_qq = qq_base + int(MD5(wx_user_id)[:8], 16) % 100000

    Args:
        wx_user_id: 微信用户 ID（WeChatBot SDK 提供的原始 ID）
        qq_base: 伪 QQ 号段基址，默认 800000000

    Returns:
        {wx_user_id, qq_base, fake_qq, algorithm}
    """
    fake_qq = compute_fake_qq(wx_user_id, qq_base)
    return {
        "wx_user_id": wx_user_id,
        "qq_base": qq_base,
        "fake_qq": fake_qq,
        "algorithm": "fake_qq = qq_base + int(MD5(wx_user_id)[:8], 16) % 100000",
    }


# =============================================================================
# 查询二维码
# =============================================================================


@router.get("/qrcode")
async def get_wechat_qrcode(_=Depends(verify_admin)) -> dict:
    """查询微信登录二维码。

    当前 WeChatBot SDK 的 login() 在服务端控制台输出二维码，
    不提供程序化获取接口。此端点返回 SDK 是否支持二维码获取以及登录状态。

    若 logged_in = True 表示已登录，无需扫码；
    若 logged_in = False 且 qr_supported = False，
    请通过服务端控制台查看二维码或执行 /relogin 触发重新登录。
    """
    adapter = _get_wechat_adapter()
    qr_url = await adapter.try_get_qrcode_url()
    return {
        "logged_in": adapter._logged_in,
        "qr_available": qr_url is not None,
        "qr_url": qr_url,
        "qr_text": qr_url or "No QR URL available. Use /relogin to trigger a new login.",
    }
