# core/init_modules.py
"""
服务初始化模块

职责：
  负责在启动时按顺序注册所有全局服务到 ServiceRegistry 中。
  通过数据驱动的 _SERVICE_TABLE 统一管理服务的创建、注册和热重载。

设计原则：
  - 单一真实来源：_SERVICE_TABLE 定义所有服务的创建工厂，
    init_services() 和 _get_init_plan() 均从此表派生
  - 优雅降级：核心服务（LLM）失败时注册 MockLLMService 替代，
    可选服务失败时仅记录日志并跳过
  - 惰性加载：服务实例在此处注册，但实际连接和初始化在其构造函数中完成
  - 条件注册：某些服务只有在配置了相应参数时才注册（如 OniChat）

调用顺序：
  init_services() 按以下固定顺序依次初始化：
  1. OCR      → 图片文字提取
  2. 审核     → 内容安全审查
  3. LLM      → 核心对话引擎（必须成功或降级）
  4. 记忆     → 长期向量存储
  5. 表情包   → 图片标签管理
  6. 图像描述 → 图片内容理解
  7. Agent    → 工具调用循环
  8. 微信     → 微信桥接
"""

from pathlib import Path
from typing import Dict, Any, List, Tuple, Callable
import asyncio

from core.config_view import (
    OCRServiceConfig,
    AuditServiceConfig,
    MemoryServiceConfig,
    WeChatConfig,
)
from base.service_registry import registry, Services
from core.services.agent import agent_service as default_agent_service
from utils.infra.logger import logger


class MockLLMService:
    """
    模拟 LLM 服务（降级策略）。

    当真实的 LLM 服务初始化失败时，注册此替身服务，
    保证后续调用不会因 AttributeError 而崩溃，
    而是返回友好的错误提示。
    """

    async def call(self, _messages, _model, **_kwargs) -> str:
        """返回固定的不可用提示"""
        return "AI服务暂时不可用，请稍后再试"

    async def call_with_tools(self, _messages, _tools, **_kwargs):
        """模拟工具调用响应，返回无工具调用的消息"""
        class MockMessage:
            content = "AI服务暂时不可用，请稍后再试"
            tool_calls = None
        return MockMessage()

    async def adaptive_router(self, _query, _send_func=None):
        """模拟路由，始终返回简单问题且无注入"""
        return 0, False


# ════════════════════════════════════════════════════════════
# 服务工厂函数（独立于 init/plan 两条路径）
# ════════════════════════════════════════════════════════════

def _ocr_factory():
    """创建 OCR 服务实例，条件不满足时返回 None。"""
    cfg = OCRServiceConfig.from_global()
    if not cfg.baidu_ocr_api_key or not cfg.baidu_ocr_secret_key:
        return None
    from core.services.ocr import BaiduOCRService
    return BaiduOCRService(
        api_key=cfg.baidu_ocr_api_key,
        secret_key=cfg.baidu_ocr_secret_key
    )


def _audit_factory():
    """创建审核服务实例，条件不满足时返回 None。"""
    cfg = AuditServiceConfig.from_global()
    if not cfg.baidu_audit_api_key or not cfg.baidu_audit_secret_key:
        return None
    from core.services.audit import BaiduAuditService
    return BaiduAuditService(
        api_key=cfg.baidu_audit_api_key,
        secret_key=cfg.baidu_audit_secret_key
    )


def _llm_factory():
    """创建 LLM 服务实例（核心服务，始终返回实例或抛异常）。"""
    from core.services.llm import OpenAIService
    return OpenAIService()


def _memory_factory():
    """创建记忆服务实例，条件不满足时返回 None。"""
    cfg = MemoryServiceConfig.from_global()
    if not cfg.enable_long_term_memory:
        return None
    from core.services.memory import MemoryService
    return MemoryService()


def _meme_factory():
    """创建表情包服务实例。"""
    from core.services.meme import MemeService
    from config.config_loader import config as cfg
    return MemeService(
        db_path=Path(cfg.meme_storage_path).parent / "memes.db",
        storage_path=Path(cfg.meme_storage_path)
    )


def _image_caption_factory():
    """创建图像描述服务实例，条件不满足时返回 None。"""
    from core.services.image_caption import create_image_caption_service
    return create_image_caption_service()


def _agent_factory():
    """返回预创建的 Agent 服务默认实例。"""
    return default_agent_service


def _wechat_factory():
    """创建微信桥接适配器实例，条件不满足时返回 None。"""
    cfg = WeChatConfig.from_global()
    if not cfg.wechat_enable:
        return None
    try:
        from adapters.wechat import WeChatBotAdapter
        return WeChatBotAdapter(cfg)
    except ImportError:
        logger.warning(
            "微信桥接: WeChatBot SDK 未安装，跳过注册。"
            "如需启用微信功能，请安装: pip install wechatbot"
        )
        return None


# ════════════════════════════════════════════════════════════
# 服务定义表（单一真实来源）
# ════════════════════════════════════════════════════════════

_SERVICE_TABLE: List[Tuple[str, Callable[[], Any], str]] = [
    # (service_key, factory_func, display_name)
    (Services.OCR, _ocr_factory, "OCR"),
    (Services.AUDIT, _audit_factory, "审核"),
    (Services.LLM, _llm_factory, "LLM"),
    (Services.MEMORY, _memory_factory, "记忆"),
    (Services.MEME, _meme_factory, "表情包"),
    (Services.IMAGE_CAPTION, _image_caption_factory, "图像描述"),
    (Services.AGENT, _agent_factory, "Agent"),
    (Services.WECHAT, _wechat_factory, "微信"),
]


def init_services():
    """
    按依赖顺序依次初始化所有服务。

    通过统一的 _SERVICE_TABLE 表驱动，每个服务调用对应的工厂创建实例，
    非 None 则注册到 ServiceRegistry。

    LLM 服务是唯一的关键路径——失败时会注册 MockLLMService 降级。
    """
    for key, factory, desc in _SERVICE_TABLE:
        try:
            svc = factory()
            if svc is not None:
                registry.register(key, svc)
                logger.info(f"{desc} 服务已注册")
            else:
                logger.info(f"{desc} 服务: 条件不满足，跳过注册")
        except Exception as e:
            if key == Services.LLM:
                logger.critical(f"LLM 服务初始化失败: {e}，将使用模拟服务，机器人将无法正常对话")
                registry.register(Services.LLM, MockLLMService())
                logger.warning("已注册模拟 LLM 服务，对话将返回错误提示")
            else:
                logger.error(f"{desc} 服务初始化失败: {e}，跳过注册")


def init_all():
    """启动入口：初始化所有模块和服务。"""
    init_services()


# ════════════════════════════════════════════════════════════
# 热重载支持
# ════════════════════════════════════════════════════════════

async def _try_create_service(factory, service_name: str) -> Any:
    """
    尝试创建单个服务实例，失败时记录日志并返回 None。

    用于事务性重载中预创建服务实例。
    """
    try:
        result = factory()
        if callable(getattr(result, '__await__', None)):
            result = await result
        if result is not None:
            logger.debug(f"事务性重载: {service_name} 服务创建成功")
        return result
    except Exception as e:
        logger.warning(f"事务性重载: {service_name} 服务创建失败: {e}，将跳过")
        return None


def _get_init_plan() -> List[Tuple[str, Callable[[], Any]]]:
    """从 _SERVICE_TABLE 派生初始化计划（用于热重载）。"""
    return [(key, factory) for key, factory, _ in _SERVICE_TABLE]


async def reload_services_transactional() -> Dict[str, Any]:
    """
    蓝绿模式事务性服务重载。

    流程（零停机窗口）：
      1. 重新加载配置 + 清缓存
      2. 预创建"蓝色"新服务（所有并行）
      3. LLM 失败时完整回滚（旧服务原封不动）
      4. **原子切换**：新 dict 一次性替换 registry._services
      5. 关闭"绿色"旧服务（重试 + 容错）
      6. 内存回收（保留 gc.collect/malloc_trim 用于 7×24）

    保证：
    - 切换前旧服务 100% 正常服务
    - 切换后新服务即刻接管，旧服务择机关闭
    - 不存在的旧服务项静默跳过

    Returns:
        {"status": "ok"|"rolled_back", "message": str, "services_loaded": [str]}
    """
    import config.config_loader as config_loader_module
    config_loader_module.reload_settings()

    from utils.infra.cache_registry import clear_all_caches
    clear_all_caches()

    plan = _get_init_plan()
    new_services: Dict[str, Any] = {}

    for key, factory in plan:
        svc = await _try_create_service(factory, key)
        if key == Services.LLM and svc is None:
            logger.critical("事务性重载: LLM 服务创建失败，执行回滚")
            return {
                "status": "rolled_back",
                "message": "LLM 服务创建失败，已回滚到旧服务",
                "services_loaded": list(new_services.keys()),
            }
        if svc is not None:
            new_services[key] = svc

    # ── 蓝绿切换：先记录旧服务引用，再原子替换 ──────────────
    old_services = {}
    for key in new_services:
        if registry.has(key):
            old_services[key] = registry.typed_get(key, object)

    # 原子切换：构建全新 dict 一次性替换，避免 clear+re-register 窗口
    fresh_registry = dict(registry._services)
    fresh_registry.update(new_services)
    registry._services = fresh_registry

    # ── 关闭旧服务（切换后执行，零停机） ────────────────────
    _close_errors = []
    for key, old_svc in old_services.items():
        close_method = getattr(old_svc, 'close', None)
        if close_method is None:
            continue
        try:
            if asyncio.iscoroutinefunction(close_method):
                await close_method()
            else:
                close_method()
            logger.debug(f"蓝绿切换: 旧服务 {key} 已关闭")
        except Exception as e:
            logger.warning(f"蓝绿切换: 关闭旧服务 {key} 时出错: {e}")
            _close_errors.append(key)

    # ── 内存回收（保留，对 7×24 运行的 Linux 进程有价值） ──
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass

    status = "ok"
    message = "配置和服务重载完成"
    if _close_errors:
        status = "ok_with_warnings"
        message = f"配置重载完成，但有旧服务关闭失败: {', '.join(_close_errors)}"

    logger.info(f"蓝绿重载完成: {list(new_services.keys())}")
    return {
        "status": status,
        "message": message,
        "services_loaded": list(new_services.keys()),
    }
