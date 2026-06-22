# core/application.py
"""
应用生命周期管理（Application）

将 bot.py 中原本扁平、模块级的启动流程封装为显式的 Application 类，
每个阶段有明确的职责、异常处理和日志记录。

启动阶段：
  0. bootstrap()       — 前置初始化：配置同步、日志、入口配置校验
  1. init_nonebot()    — NoneBot 初始化 + 适配器注册
  2. init_services()   — 服务初始化（init_modules.init_all）
  3. validate_config() — 运行时配置校验
  4. bind_handlers()   — 事件处理器绑定
  5. mount_webui()     — WebUI 管理界面挂载（可选）
  6. mount_wechat()    — 微信桥接启动（可选）
  7. run()             — 进入 NoneBot 事件循环（阻塞）

使用方式（bot.py）：
    from core.application import Application
    app = Application()
    app.run()
"""

import asyncio
import os
import time
from pathlib import Path

import nonebot
from nonebot.adapters.onebot.v11 import Adapter as ONEBOT_V11_ADAPTER, Bot as OneBotBot
from loguru import logger as loguru_logger

from core.config_view import EntryConfig
from core.init_modules import init_all
from config.logging_config import setup_root_logger, setup_nonebot_log_level
from config.config_loader import validate_current_config
from config.config_loader import config as _raw_config
from config.constants import sync_webui_editable_fields, validate_field_visibility
from utils.infra.logger import logger
from utils.text.text_utils import mask_qq


class Application:
    """
    应用生命周期管理器。

    封装 Jstart 的完整启动流程，提供：
    - 显式的阶段划分（bootstrap / init_nonebot / init_services / ...）
    - 按需执行（如不挂载 WebUI）
    - 一致的异常处理模式
    - 可测试性（各阶段可单独调用）
    """

    def __init__(self):
        self.driver = None
        self._bot_connect_last_time: dict = {}

    # ════════════════════════════════════════════════════════════
    # 阶段 0: 前置初始化
    # ════════════════════════════════════════════════════════════

    def bootstrap(self) -> EntryConfig:
        """前置初始化：配置同步、日志、入口配置校验。"""
        sync_webui_editable_fields()

        cfg = EntryConfig.from_global()
        os.environ["LOG_LEVEL"] = cfg.log_level

        setup_root_logger()
        logger.info("日志级别已设置为 %s", cfg.log_level)

        if cfg.admin_ids == (987654321,):
            logger.warning(
                "管理员ID列表仍为默认值 [987654321]，"
                "请修改 .env 或 config.py 中的 ADMIN_IDS 以正确配置管理员权限"
            )
        if not cfg.content_blacklist:
            logger.warning("内容黑名单为空，本地敏感词过滤功能已禁用")

        # 字段可见性校验
        sync_webui_editable_fields()
        results = validate_field_visibility()
        for level, msg in results:
            if level == "success":
                logger.success(msg)
            elif level == "error":
                logger.warning(msg)
            else:
                logger.info(msg)

        return cfg

    # ════════════════════════════════════════════════════════════
    # 阶段 1: NoneBot 初始化 + 适配器注册
    # ════════════════════════════════════════════════════════════

    def init_nonebot(self, cfg: EntryConfig) -> None:
        """初始化 NoneBot 并注册 OneBot V11 适配器。"""
        nonebot.init(
            host=cfg.host,
            port=cfg.port,
            log_level=cfg.log_level,
            command_start=cfg.command_start,
        )

        driver = nonebot.get_driver()
        driver.register_adapter(ONEBOT_V11_ADAPTER)

        setup_nonebot_log_level()

        # 连接事件回调
        @driver.on_bot_connect
        async def _on_bot_connect(bot: OneBotBot):
            now = time.time()
            last = self._bot_connect_last_time.get(bot.self_id, 0)
            if now - last > 5:  # 5秒内去重
                self._bot_connect_last_time[bot.self_id] = now
                logger.success(f"机器人 {mask_qq(bot.self_id)} 已连接")

        # loguru 文件输出
        log_file = Path(__file__).resolve().parent.parent / "logs" / "console.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        loguru_logger.add(
            str(log_file),
            rotation="10 MB",
            retention=5,
            level=cfg.log_level,
            format="{time:MM-DD HH:mm:ss} [{level}] {name} | {message}",
        )

        self.driver = driver

    # ════════════════════════════════════════════════════════════
    # 阶段 2: 服务初始化
    # ════════════════════════════════════════════════════════════

    def init_services(self) -> None:
        """初始化所有核心服务（LLM / 记忆 / OCR / 审核等）。"""
        init_all()

    # ════════════════════════════════════════════════════════════
    # 阶段 3: 配置校验
    # ════════════════════════════════════════════════════════════

    def validate_config(self) -> None:
        """运行时配置校验，失败仅记录日志不影响启动。"""
        try:
            validate_current_config()
        except Exception as e:
            logger.error(f"配置校验过程中发生异常，但不影响启动: {e}")

    # ════════════════════════════════════════════════════════════
    # 阶段 4: 事件处理器绑定
    # ════════════════════════════════════════════════════════════

    def bind_handlers(self) -> None:
        """导入事件处理器并绑定到 NoneBot。"""
        # 主消息处理器（handlers.message 使用 NoneBot 装饰器）
        import handlers.message  # noqa: F401

        # 通过 dispatcher 注册的命令/处理器绑定到 NoneBot
        from core.event_bindings import bind_all

        bind_all()

    # ════════════════════════════════════════════════════════════
    # 阶段 5: WebUI 挂载（可选）
    # ════════════════════════════════════════════════════════════

    def mount_webui(self) -> None:
        """挂载 WebUI 管理界面到 NoneBot ASGI 应用（可选）。"""
        if not _raw_config.webui_enabled:
            logger.info("WebUI 未启用，跳过挂载")
            return
        try:
            from webui.server import mount_webui

            mount_webui()
            logger.info("WebUI 已成功挂载")
        except ImportError as e:
            logger.warning(f"WebUI 模块导入失败，请安装依赖并确保 webui 目录存在: {e}")
        except Exception as e:
            logger.error(f"WebUI 挂载失败: {e}", exc_info=True)

    # ════════════════════════════════════════════════════════════
    # 阶段 6: 微信桥接（可选）
    # ════════════════════════════════════════════════════════════

    def mount_wechat(self) -> None:
        """配置微信桥接启动（可选）。"""
        try:
            from handlers.wechat_bridge import setup_wechat_bridge

            setup_wechat_bridge(self.driver)
        except Exception as e:
            logger.error(f"微信桥接启动配置失败: {e}")

    # ════════════════════════════════════════════════════════════
    # 完整启动流程
    # ════════════════════════════════════════════════════════════

    def run(self) -> None:
        """执行完整启动流程，阻塞至 NoneBot 停止。"""
        cfg = self.bootstrap()
        self.init_nonebot(cfg)
        self.init_services()
        self.validate_config()
        self.bind_handlers()
        self.mount_webui()
        self.mount_wechat()

        # 全局异常处理器
        loop = asyncio.get_event_loop()

        def _handle_global_exception(event_loop, context):
            msg = context.get("exception", context["message"])
            if isinstance(context.get("exception"), asyncio.CancelledError):
                logger.warning(f"任务被取消: {msg}")
            else:
                logger.error(f"全局异常: {msg}")

        loop.set_exception_handler(_handle_global_exception)

        # 启动 NoneBot
        try:
            logger.info("开始启动 NoneBot2 服务...")
            setattr(self.driver, "_start_time", time.time())
            nonebot.run()
        except Exception as e:
            logger.error(f"启动失败: {e}", exc_info=True)
