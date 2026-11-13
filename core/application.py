# core/application.py
"""
应用生命周期管理（Application）

将 bot.py 中原本扁平、模块级的启动流程封装为显式的 Application 类，
每个阶段有明确的职责、异常处理和日志记录。

启动阶段：
  0. bootstrap()       — 前置初始化：配置同步、日志、入口配置校验
  1. init_framework()  — 框架初始化（通过 NoneBotRuntime 封装）
  2. init_services()   — 服务初始化（init_modules.init_all）
  3. validate_config() — 运行时配置校验
  4. bind_handlers()   — 事件处理器绑定
  5. mount_webui()     — WebUI 管理界面挂载（可选）
  6. mount_wechat()    — 微信桥接启动（可选）
  7. run()             — 进入事件循环（阻塞）

使用方式（bot.py）：
    from core.application import Application
    app = Application()
    app.run()
"""

import asyncio
import os
import time

from base.runtime import RuntimeProtocol
from config.config_loader import config as _raw_config
from config.config_loader import validate_current_config, validate_field_visibility
from config.logging_config import setup_root_logger
from core.config_view import EntryConfig
from core.init_modules import init_all
from core.services.resource_monitor import ResourceMonitor
from utils.infra.logger import logger
from utils.text.text_utils import mask_qq


class Application:
    """
    应用生命周期管理器。

    封装 Jstart 的完整启动流程，提供：
    - 显式的阶段划分（bootstrap / init_framework / init_services / ...）
    - 按需执行（如不挂载 WebUI）
    - 一致的异常处理模式
    - 可测试性（各阶段可单独调用）
    - 运行时可注入（接受 RuntimeProtocol 实现，便于测试和替换框架）
    """

    def __init__(self, rt: RuntimeProtocol | None = None):
        """初始化应用。

        Args:
            rt: 可选的 RuntimeProtocol 实现（便于测试注入），默认使用 NoneBotRuntime。
        """
        if rt is not None:
            self.runtime = rt
        else:
            from core.runtime import NoneBotRuntime
            self.runtime = NoneBotRuntime()
        self._bot_connect_last_time: dict = {}
        self._resource_monitor: ResourceMonitor = ResourceMonitor()

    # ════════════════════════════════════════════════════════════
    # 阶段 0: 前置初始化
    # ════════════════════════════════════════════════════════════

    def bootstrap(self) -> EntryConfig:
        """前置初始化：配置同步、日志、入口配置校验。"""
        cfg = EntryConfig.from_global()
        os.environ["LOG_LEVEL"] = cfg.log_level

        setup_root_logger()
        logger.info("日志级别已设置为 %s", cfg.log_level)

        if cfg.admin_ids == [987654321]:
            logger.warning(
                "管理员ID列表仍为默认值 [987654321]，"
                "请修改 .env 或 config.py 中的 ADMIN_IDS 以正确配置管理员权限"
            )
        if not cfg.content_blacklist:
            logger.warning("内容黑名单为空，本地敏感词过滤功能已禁用")

        # 字段可见性校验（可写字段集合已由 _create_settings 自动派生）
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
    # 阶段 1: 框架初始化 + 适配器注册
    # ════════════════════════════════════════════════════════════

    def init_framework(self, cfg: EntryConfig) -> None:
        """初始化框架并注册适配器（委托给 NoneBotRuntime）。"""
        self.runtime.init(cfg)

        # 注册当前协议适配器（供 handlers/message.py 等使用）
        # 扩展点：新平台适配器只需实现 ProtocolAdapter 并在此注册，
        # 之后可通过 cfg.protocol_adapter 选择（默认 onebot_v11）。
        from adapters import create_adapter, register_adapter, set_adapter
        from adapters.onebot_v11 import OneBotProtocolAdapter
        from adapters.qqbot.adapter import QQBotProtocolAdapter
        from adapters.wechat.adapter import WeChatProtocolAdapter

        register_adapter("onebot_v11", lambda _cfg: OneBotProtocolAdapter())
        register_adapter("wechat", lambda _cfg: WeChatProtocolAdapter())
        register_adapter("qqbot", lambda _cfg: QQBotProtocolAdapter())
        adapter_name = str(
            getattr(cfg, "protocol_adapter", "") or "onebot_v11"
        )
        set_adapter(create_adapter(adapter_name, cfg))

        # Bot 连接事件回调（应用层逻辑：去重 + 日志 + 断线告警状态维护）
        self.runtime.on_bot_connect(self._on_bot_connect)
        self.runtime.on_bot_disconnect(self._on_bot_disconnect)

    async def _on_bot_connect(self, bot) -> None:
        """Bot 连接回调：去重日志记录 + 解除断线告警。"""
        now = time.time()
        last = self._bot_connect_last_time.get(bot.self_id, 0)
        if now - last > 5:  # 5秒内去重
            self._bot_connect_last_time[bot.self_id] = now
            logger.success(f"机器人 {mask_qq(bot.self_id)} 已连接")
        # 重连成功时解除断线告警状态
        self._resource_monitor.clear_disconnect(str(bot.self_id))

    async def _on_bot_disconnect(self, bot) -> None:
        """Bot 断开回调：记录断线时间，供资源监控告警。"""
        self._resource_monitor.register_disconnect(str(bot.self_id))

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
        """导入事件处理器并绑定到框架。"""
        # 主消息处理器（handlers.message 使用 NoneBot 装饰器，副作用导入）
        import handlers.message  # noqa: F401  # pyright: ignore[reportUnusedImport]

        # 通过 dispatcher 注册的命令/处理器绑定到 NoneBot
        from core.event_bindings import bind_all

        bind_all()

    # ════════════════════════════════════════════════════════════
    # 阶段 5: WebUI 挂载（可选）
    # ════════════════════════════════════════════════════════════

    def mount_webui(self) -> None:
        """挂载 WebUI 管理界面到 ASGI 应用（可选）。"""
        if not _raw_config.webui_enabled:
            logger.info("WebUI 未启用，跳过挂载")
            return
        try:
            # 注入运行时上下文到 WebUI
            from webui import set_asgi_app, set_bot_provider, set_start_time

            set_asgi_app(self.runtime.asgi_app)
            set_bot_provider(self.runtime.get_bot)
            # runtime.run() 尚未执行，start_time 还是 0.0，直接用当前时间
            set_start_time(time.time())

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

            # setup_wechat_bridge 返回启动协程列表，注册到 runtime
            startup_coros = setup_wechat_bridge()
            for coro in startup_coros:
                self.runtime.on_startup(coro)
        except Exception as e:
            logger.error(f"微信桥接启动配置失败: {e}")

    # ════════════════════════════════════════════════════════════
    # 阶段 6.5: 官方 QQ Bot 桥接（可选）
    # ════════════════════════════════════════════════════════════

    def mount_qqbot(self) -> None:
        """配置官方 QQ Bot 桥接（WebSocket 网关或 Webhook 回调）启动。"""
        try:
            from handlers.qqbot_bridge import (
                mount_qqbot_webhook,
                setup_qqbot_bridge,
            )

            startup_coros = setup_qqbot_bridge()
            for coro in startup_coros:
                self.runtime.on_startup(coro)
            mount_qqbot_webhook(self.runtime.asgi_app)
        except Exception as e:
            logger.error(f"官方 QQ Bot 桥接启动配置失败: {e}")

    # ════════════════════════════════════════════════════════════
    # 完整启动流程
    # ════════════════════════════════════════════════════════════

    def run(self) -> None:
        """执行完整启动流程，阻塞至框架停止。"""
        try:
            cfg = self.bootstrap()
            self.init_framework(cfg)
            self.init_services()
            self.validate_config()
            self.bind_handlers()
            self.mount_webui()
            self.mount_wechat()
            self.mount_qqbot()

            # 全局异常处理器（通过 on_startup 在正确的事件循环上注册）
            async def _setup_exception_handler():
                loop = asyncio.get_running_loop()
                def _handle_global_exception(_event_loop, context):
                    msg = context.get("exception") or context.get("message", str(context))
                    if isinstance(context.get("exception"), asyncio.CancelledError):
                        logger.warning(f"任务被取消: {msg}")
                    else:
                        logger.error(f"全局异常: {msg}")
                loop.set_exception_handler(_handle_global_exception)

            self.runtime.on_startup(_setup_exception_handler)

            # 启动资源监控（内存/断线告警）
            self.runtime.on_startup(self._resource_monitor.start)

            # 将关闭流程注册到框架自身的事件循环（on_shutdown 钩子），
            # 避免 run() 返回（旧事件循环已关闭）后在新循环中跨循环执行 shutdown
            # （绑定旧循环的句柄/Task 在跨循环操作时可能产生未预期行为）
            self.runtime.on_shutdown(self.shutdown)

            # 启动事件循环
            self.runtime.run()
        finally:
            # 兜底：启动阶段异常或框架未执行关闭钩子时仍执行清理（shutdown 幂等，可重复调用）
            try:
                asyncio.run(self.shutdown())
            except Exception as e:
                logger.error(f"关闭流程异常: {e}")

    async def shutdown(self) -> None:
        """优雅关闭：释放资源、关闭后台任务。

        顺序：
          0. 停止资源监控
          1. 关闭 Skill 进程池（Worker 子进程）
          2. 关闭所有注册服务（记忆服务会持久化 recent_facts，LLM 等如有 close 方法）

        幂等：可多次调用，重复关闭不报错。
        """
        from base.service_registry import registry

        # 0. 停止资源监控（幂等）
        await self._resource_monitor.stop()

        # 1. Skill 进程池（全局单例，由 core/services/skill_runner.py 维护）
        try:
            from core.services.skill_runner import skill_process_pool
            if skill_process_pool._workers:
                await skill_process_pool.shutdown()
        except Exception as e:
            logger.warning(f"关闭 Skill 进程池失败: {e}")

        # 2. 关闭所有注册服务（关闭所有带 close 方法的服务）
        close_errors = []
        for key in list(registry.all_services.keys()):
            try:
                svc = registry.typed_get_or_none(key, object)
                close_method = getattr(svc, "close", None)
                if close_method is None:
                    continue
                if asyncio.iscoroutinefunction(close_method):
                    await close_method()
                else:
                    close_method()
            except Exception as e:
                close_errors.append((key, e))
        if close_errors:
            for key, e in close_errors:
                logger.warning(f"关闭服务 {key} 失败: {e}")
        logger.info("应用已优雅关闭")
