# 测试指南

> **相关 ADR**：[ADR-0015: 测试隔离策略](archive/adr/0015-test-isolation-strategy.md)、[ADR-0019: 上下文范式与插件树](archive/adr/0019-context-paradigm-and-plugin-tree.md)

> **注意（ADR-0019 生效中）**：`ServiceRegistry.isolate()` 正在从"测试专用快照"升级为一等
> **isolate realm**（同一键在不同 realm 解析）。测试隔离的用法保持可用；新增组件测试应遵循
> ADR-0019 的验证清单（effect 无残留、依赖驱动激活、换件事务性），而非只断言最终状态。

测试套件位于 `tests/` 目录，**外部依赖全 Mock，跨平台兼容**。

---

## 一、运行方式

```bash
# 全量测试（推荐）
python -m pytest tests/ --benchmark-skip

# 带详细输出
python -m pytest tests/ --benchmark-skip -v

# 仅运行特定模块
python -m pytest tests/webui/test_webui_api.py tests/memory/test_file_memory_backend.py -v

# 运行 P1-P3 新增测试（消息聚集 / AI 检索）
python -m pytest tests/pipeline/test_message_aggregator.py tests/memory/test_ai_retrieval.py -v

# 子进程隔离运行
python tests/run_all_tests.py

# 仅基准测试
python -m pytest tests/benchmarks/test_benchmarks.py -v
```

> 覆盖率：`pytest-cov` 未安装也未配置（见 [pyproject.toml](../pyproject.toml)），如需要请先加入依赖。

## 二、测试覆盖范围

| 类别 | 说明 |
|------|------|
| **核心逻辑** | 配置加载、限流、熔断器、路由、上下文管理、消息管线编排、管线回滚、启动生命周期 |
| **运行期监控** | `ResourceMonitor` 内存/CPU/磁盘 IO/断线告警（阈值/冷却/恢复/无 psutil 降级）、踢人风暴滑动窗口与冷却去重（`tests/core/services/test_resource_monitor.py` / `test_kick_storm.py`） |
| **消息聚集** | `MessageAggregator` 超时/最大片段/跨会话隔离（`tests/pipeline/test_message_aggregator.py` — 25 个测试） |
| **AI 检索** | `AIRetrievalGateway` 检索计划/相关性评分/缺失检测/截断 JSON 修复/降级（`tests/memory/test_ai_retrieval.py` — 27 个测试） |
| **服务层** | 表情包 CRUD、内容审核、Agent 工具调用、OCR、长期记忆 |
| **Agent 工具** | 本地 RAG、URL 获取（含 MediaWiki API 直取）、工具注册表、**知识库 Markdown 写入器**（front-matter 序列化 / 就地更新 / 追加 round-trip / 块分隔符注入拒绝 / 写前校验回退）与 `oni_wiki` 工具（本地命中 / API 写回 / 后台刷新 / 跳过窗口 / 故障错误码阻断写入；写测试全部走 `tests/.tmp/` 临时目录，内置真实数据只读校验） |
| **记忆系统** | FTS5 全文检索、CJK 相关性评分、多路召回策略、实体提取、叙事摘要、事实缓冲、备份维护 |
| **协议适配** | OneBot 核心方法、消息编解码、协议前置通路、官方 QQ Bot 适配器（事件/发送/网关/Webhook/队列）、CQ 码解析层、命名空间身份、最近来源注册表 |
| **插件框架** | 插件基类、注册表（注册/发现/过滤）、钩子混入（异常隔离/超时/链式传递） |
| **WebUI** | ~95 项无外部依赖的 API 端点测试（含文件管理在线编辑：白名单 / 编码嗅探 / 二进制拒绝 / .bak 备份 / settings.json 拒绝直写） |
| **集成测试** | 端到端流程、协议前置通路 |
| **命令模块** | 动作命令、表情包 CRUD、管理员命令、事件注册中心、协议能力门控分发 |
| **Agent 化（P0–P2）** | 回复工具三态与审核、拟人延迟、被动回复配额、会话 inbox/快照/去重、事件总线、wait 工具、决策闸门、token 预算（`tests/core/test_reply_sink.py`、`test_agent_session.py`、`test_session_drain.py`、`test_agent_p2.py`、`test_event_bus.py`、`tests/core/tools/test_wait_tool.py`、`tests/utils/text/test_human_pacing.py`） |
| **事件处理器** | 戳一戳响应、表情包自动收集、消息去重 |
| **管线步骤** | 审核/图像处理/路由/记忆步骤、上下文安全扫描 |
| **配置** | 预设完整性、ConfigView 字段覆盖 |
| **外部契约** | 离线 schema 校验（LLM/Embedding/OCR 请求格式） |
| **基准测试** | FTS5 检索延迟、并发吞吐量、热重载耗时 |

## 三、编写新测试

### 基本原则

1. **文件命名**：`tests/<模块目录>/test_<子模块>.py`（目录结构与源码镜像对齐，例如 `tests/core/services/test_llm_service.py` 对应 `core/services/llm.py`；跨模块契约与性能基准分别放 `tests/contracts/`、`tests/benchmarks/`）
2. **测试函数命名**：`async def test_function_scenario()` 或 `def test_function_edge_case()`。注意 `pyproject.toml` 未配置 `asyncio_mode`，async 测试需显式标注 `@pytest.mark.asyncio`，或使用 `unittest.TestCase` 风格编写
3. **Mock 所有外部依赖**：不依赖真实网络、数据库或 OneBot 实现
4. **配置注入**：使用 `Configurable` 混入类的构造函数注入 Mock 配置

### 测试配置注入示例

```python
from core.config_view import MyServiceConfig
from core.services.my_service import MyService

def test_with_custom_config():
    cfg = MyServiceConfig(api_key="test-key", timeout=10)
    service = MyService(cfg=cfg)  # 注入配置，不依赖全局
```

### ServiceRegistry 隔离测试

```python
from base.service_registry import registry, Services

def test_isolated_registry():
    with registry.isolate():  # 上下文管理器自动保存/恢复
        registry.register(Services.LLM, mock_llm)
        assert Services.llm() is mock_llm
    assert Services.llm() is None  # 已恢复
```

### 跨平台注意事项

- **路径分隔符**：使用 `Path` 而非字符串拼接
- **文件编码**：显式指定 `encoding="utf-8"`
- **异步超时**：`asyncio.wait_for` 行为与 Windows/Ubuntu 一致

---

## 四、基准测试

基准测试定义在 `tests/benchmarks/test_benchmarks.py` 中，包含 FTS5 检索延迟、并发吞吐量、热重载耗时、RTK 过滤延迟等性能断言。默认值已在测试代码中明确声明，每次运行测试时自动验证，无需在此独立维护。

---

## 五、测试套件概况

> 以下数据基于 [`tests/`](../tests/) 目录静态分析，为当前快照（由 architecture.md 附 C 迁入）。

| 指标 | 数值 |
|------|------|
| 测试文件数 | 125 个（另有 `tests/conftest.py`、`tests/run_all_tests.py`、`tests/__init__.py`、`tests/tmp_utils.py` 四个非测试 .py 文件） |
| 测试用例数（`def test_` + subtests） | ~1896 个（以全量 pytest 运行输出为准，`-n 4` 实测 1893 passed + 3 subtests） |
| 覆盖子目录 | 25 个（adapters/、base/、benchmarks/、commands/、config/、contracts/、core/、core/plugins/、core/services/、core/tools/、handlers/、integration/、memory/、pipeline/、pipeline/steps/、skills/、utils/infra/、utils/media/、utils/media/image_caption/、utils/network/、utils/parser/、utils/state/、utils/text/、utils/throttle/、webui/） |
| pytest 配置 | [`pyproject.toml`](../pyproject.toml#L121-L125)（testpaths + filterwarnings，**无 `--cov` 配置**） |
| 覆盖率工具 | **未安装也未配置**（coverage.py / pytest-cov 缺失） |
| CI 强制阈值 | **无**（[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) 运行 `ruff check .` 与 `pytest --benchmark-skip`，不收集覆盖率） |
| 测试子目录 `__init__.py` | **仅顶层存在**，25 个子目录均缺失 |

> 除 ADR-0015 的隔离策略外，`tests/conftest.py` 还有一个 autouse 夹具 `_isolate_tool_results`：
> 把工具结果落盘根目录（`utils.text.tool_result_store.DEFAULT_BASE_DIR`）重定向到 pytest `tmp_path`，
> 避免跑测试时在仓库 `data/tool-results/` 下堆积垃圾文件。
>
> 测试隔离策略详见 [ADR-0015：测试隔离策略](archive/adr/0015-test-isolation-strategy.md)；`ServiceRegistry.isolate()` 与 `GlobalState.reset()` 的具体用法见上方 [三、编写新测试](#三编写新测试)。实际覆盖率数字需通过 `pytest --cov` 运行时采集。

---

> 详细的 Mock 工具、conftest 机制、数据工厂函数等请阅读 `tests/conftest.py` 和 `tests/run_all_tests.py` 源码。
