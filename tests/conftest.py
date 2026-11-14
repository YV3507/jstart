#!/usr/bin/env python3
# tests/utils/conftest.py
"""
测试配置文件
"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "needs_network: 需要真实网络连接的测试，默认跳过"
    )
    _isolate_settings_json()


@pytest.fixture(autouse=True)
def _isolate_tool_results(tmp_path, monkeypatch):
    """把工具结果落盘根目录重定向到 pytest 临时目录。

    Agent 卸载超长工具结果时会写 data/tool-results/<conversation_id>/；
    若不加隔离，跑一次全量测试就会在仓库 data/ 下留下 conv_test/test_cid 等垃圾。
    """
    monkeypatch.setattr(
        "utils.text.tool_result_store.DEFAULT_BASE_DIR", tmp_path / "tool-results"
    )


def _clean_nonebot_cache(aggressive: bool = True):
    """清理被 mock 污染的 nonebot 子模块以及缓存了 mock 引用的下游模块。

    部分测试文件（如 test_media.py, test_message_sender.py）在模块级（import 时）
    注入 MagicMock 到 sys.modules 中以通过 import 检查。当 pipeline.parser 等模块
    在污染期间被导入时，其模块命名空间中的 Bot / MessageEvent 等引用指向的是 MagicMock
    而非真正的类。即使后续 sys.modules 中的 mock 被清除，这些模块内部缓存的引用仍然
    指向 MagicMock，导致 isinstance 等操作失败。

    因此，除了清理 sys.modules 中的 mock 条目外，还需自动发现并驱逐可能缓存了
    mock 引用的下游模块，使其在后续 import 时重新加载真实模块。

    参数:
        aggressive: 是否执行项目模块驱逐（Step 2 & 3）。
            在 xdist 模式下关闭，因为各 worker 进程隔离，不存在跨测试 mock 泄露，
            且驱逐操作会破坏同 worker 内后续测试文件的模块缓存。
    """
    import types as _t
    import unittest.mock as _mock

    # Step 1: 从 sys.modules 中移除所有 nonebot 相关的 MagicMock
    for _k in list(sys.modules.keys()):
        if _k.startswith("nonebot"):
            _v = sys.modules[_k]
            if not isinstance(_v, _t.ModuleType):
                del sys.modules[_k]

    if not aggressive:
        return

    # Step 2: 自动发现被 mock 污染的下游模块（仅限项目自有模块）
    # 只扫描可能受 nonebot mock 影响的项目模块前缀，避免误驱逐
    # 第三方包（aiofiles、aiosqlite 等）已在模块级 import 时机缓存了引用，
    # 删除它们会导致 @patch 在重新导入的新模块对象上生效，而原有类的
    # __globals__ 仍指向旧模块对象，使 patch 失效。
    _PROJECT_PREFIXES = (
        "pipeline.", "commands.", "adapters.",
        "handlers.", "core.", "skills.",
    )
    mock_types = (_mock.MagicMock, _mock.Mock, _mock.AsyncMock)
    for _k in list(sys.modules.keys()):
        if not _k.startswith(_PROJECT_PREFIXES):
            continue
        _mod = sys.modules.get(_k)
        if not isinstance(_mod, _t.ModuleType):
            del sys.modules[_k]
            continue
        try:
            for _val in vars(_mod).values():
                if isinstance(_val, mock_types):
                    del sys.modules[_k]
                    break
        except Exception:
            continue

    # Step 3: 兜底驱逐 — 已知可能缓存了 mock 引用的模块
    # 这些模块在模块级 from nonebot.adapters.onebot.v11 import Bot, ... 时
    # 如果 nonebot 已被污染，其命名空间中的引用指向 MagicMock 而非真实类。
    # 自动发现可能因 timing 问题漏掉这些，因此硬编码兜底。
    # 【2026-06 重构】commands.* 和 handlers.(collector|poke) 已剥离 nonebot，
    # 不再需要放入此列表。如新增含模块级 nonebot import 的模块，请添加至此。
    _FALLBACK_MODULES = [
        "pipeline.parser",
        "pipeline.message_context",
        "pipeline.steps",
        "pipeline.steps.audit",
        "pipeline.steps.image_processing",
        "pipeline.steps.reply_generation",
        "pipeline.steps.routing",
        "pipeline.steps.memory_steps",
        "pipeline.steps.permission",
        "pipeline.security",
        "adapters.onebot_v11.bot",
        "adapters.onebot_v11.event",
        "adapters.onebot_v11.message",
    ]
    for _k in _FALLBACK_MODULES:
        sys.modules.pop(_k, None)


def _isolate_settings_json():
    """隔离真实 config/settings.json，避免测试进程读取生产配置。

    配置系统重构后（2026-08），_create_settings() 会自动化派生 WRITABLE_FIELDS
    （历史遗留的"WRITABLE_FIELDS 默认空集"时序隔离已移除），因此 settings.json
    一旦存在便会真实生效。测试须显式隔离：将 SETTINGS_JSON_PATH 重定向到
    不存在的测试专用路径（读取时返回空）。

    在 pytest_configure（测试收集前）执行而非 session fixture：部分模块在
    import 期（收集阶段）就会触发 Settings 创建，若隔离太晚，真实 settings.json
    的值会污染 _current_settings 缓存。
    需要验证 settings.json 读写逻辑的测试（如 test_hot_reload、test_webui_api）
    自行 patch 该路径指向临时文件。
    """
    from config import config_loader as _loader

    _loader.SETTINGS_JSON_PATH = Path(__file__).parent / ".test_settings.json"


@pytest.fixture(autouse=True)
def _reset_config_isolation():
    """每个测试前恢复配置隔离状态。

    部分测试对 config 模块执行 importlib.reload（如 test_presets_structure 重载
    config.config_loader），会重置 SETTINGS_JSON_PATH 为真实路径，并在重载期间
    创建缓存带真实 settings.json 值的 Settings 实例。此处统一复位：
    重定向 JSON 路径 + 清空全局 Settings 缓存，避免生产配置泄漏到后续测试。

    复位后立即预创建隔离 Settings：部分测试会在函数体内 patch pathlib.Path.stat
    （如 test_file_memory_backend），若此时才首次创建 Settings，pydantic-settings
    读取 .env 时会命中被 patch 的 stat 而崩溃。fixture setup 阶段 patch 尚未生效，
    在此预创建并缓存可避免测试体内触发新建。
    """
    from config import config_loader as _loader

    _loader.SETTINGS_JSON_PATH = Path(__file__).parent / ".test_settings.json"
    _loader._current_settings = None
    _loader.get_settings()  # 预创建隔离 Settings（setup 阶段 pathlib 未被 patch）
    yield


@pytest.fixture(autouse=True)
def _clean_nonebot_mocks():
    """
    自动清理被 mock 污染的 nonebot 子模块及下游模块缓存。

    在 xdist 并行模式下（各 worker 进程隔离），跳过项目模块的 sys.modules 驱逐，
    避免破坏同 worker 内后续测试文件的模块缓存（如 core.services）。
    """
    import os
    # xdist 各 worker 进程隔离，无需项目模块级清理
    is_xdist = os.environ.get("PYTEST_XDIST_WORKER") is not None
    _clean_nonebot_cache(aggressive=not is_xdist)
    yield
