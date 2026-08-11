# config/config_loader.py
"""
配置加载器（Pydantic Settings），负责从 .env 和环境变量读取配置。
整合 JSON 文件持久化（WebUI 配置），配置校验、热重载差异提示等功能。
"""
import json
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

import config as default_config
from config.constants import (
    FIELD_VISIBILITY,  # noqa: F401 — 重导出给 webui/api/config.py
    NUMERIC_LIST_FIELDS,
    READ_WRITE_FIELDS,  # noqa: F401 — 重导出给 webui/api/config.py
    RESTART_REQUIRED_FIELDS,
    WRITABLE_FIELDS,
    WRITE_ONLY_FIELDS,  # noqa: F401 — 重导出给 webui/api/config.py
    get_numeric_type_sets,
)
from utils.infra.logger import logger

# -------------------- JSON 存储路径（统一在 config 目录） --------------------
SETTINGS_JSON_PATH = Path(__file__).parent / "settings.json"

# 热重载/环境变量注入互斥锁：reload_settings 会临时改写进程级 os.environ，
# 且内部执行 importlib.reload(default_config)，必须串行化避免并发污染。
_reload_lock = threading.Lock()


def _convert_value_type(key: str, value: Any, *, strict: bool = False) -> Any:
    """根据字段名将值转换为预期的类型（INT/FLOAT 集合由注解类型自动派生）

    Args:
        key: 字段名
        value: 待转换值
        strict: 为 True 时 int/float 转换失败抛出 ValueError（供 WebUI 写入前校验，
            避免坏值落盘导致下次启动 Settings() 构造失败）；
            为 False 时失败返回原值（读取既有 settings.json 时的宽松转换）。
    """
    if key in NUMERIC_LIST_FIELDS:
        if isinstance(value, list):
            return [int(v) for v in value if v is not None]
        if isinstance(value, str):
            parts = [p.strip() for p in value.split(",") if p.strip()]
            return [int(p) for p in parts if p.isdigit()]
        return value
    int_fields, float_fields = get_numeric_type_sets()
    if key in int_fields:
        try:
            return int(value)
        except (ValueError, TypeError):
            if strict:
                raise
            return value
    if key in float_fields:
        try:
            return float(value)
        except (ValueError, TypeError):
            if strict:
                raise
            return value
    return value


def _load_json_overrides() -> dict[str, Any]:
    """从 config/settings.json 加载 WebUI 保存的配置，仅返回可写字段，并转换类型"""
    if not SETTINGS_JSON_PATH.exists():
        return {}
    try:
        with open(SETTINGS_JSON_PATH, encoding="utf-8") as f:
            data = json.load(f)
        result = {}
        for k, v in data.items():
            if k in WRITABLE_FIELDS:
                result[k] = _convert_value_type(k, v)
        return result
    except Exception as e:
        logger.error(f"加载 settings.json 失败: {e}")
        return {}


def write_json_settings(updates: dict[str, Any], field_whitelist: set | None = None) -> None:
    """将 WebUI 修改的配置写入 config/settings.json（只保留白名单字段且转换类型）

    读-改-写整体持有 _reload_lock：与 reload_settings 串行化，防止并发
    写入基于旧快照合并导致丢更新，也避免写入与热重载交错读取半成品文件。
    """
    if field_whitelist is None:
        field_whitelist = WRITABLE_FIELDS
    filtered = {}
    for k, v in updates.items():
        if k in field_whitelist:
            filtered[k] = _convert_value_type(k, v)
    if not filtered:
        return

    with _reload_lock:
        current = {}
        if SETTINGS_JSON_PATH.exists():
            try:
                with open(SETTINGS_JSON_PATH, encoding="utf-8") as f:
                    current = json.load(f)
            except Exception:
                logger.warning("settings.json 损坏，将被覆盖")

        current.update(filtered)
        SETTINGS_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)

        tmp_path = SETTINGS_JSON_PATH.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(current, f, indent=2, ensure_ascii=False)
        # 使用 os.replace 原子覆盖：Windows 上 Path.rename 目标已存在时会抛 FileExistsError
        os.replace(tmp_path, SETTINGS_JSON_PATH)
        logger.info(f"已写入 settings.json，更新字段: {list(filtered.keys())}")


def restore_settings_backup(backup: str | None) -> None:
    """将 settings.json 回滚到备份内容，并同步重载内存配置。

    供 WebUI 保存配置失败/校验失败回滚时调用：磁盘与内存必须一致，
    否则仅恢复文件而内存仍持有非法值，运行期服务会继续用坏配置直到重启。

    Args:
        backup: 之前的 settings.json 原文；None 表示此前文件不存在，回滚为删除文件。
    """
    with _reload_lock:
        if backup is None:
            SETTINGS_JSON_PATH.unlink(missing_ok=True)
        else:
            tmp_path = SETTINGS_JSON_PATH.with_suffix(".tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(backup)
            os.replace(tmp_path, SETTINGS_JSON_PATH)
    # 内存同步：重新加载（锁外调用，避免与上面的写互斥造成死锁）
    try:
        reload_settings()
        logger.info("settings.json 已回滚，内存配置已同步重载")
    except Exception as e:
        logger.error(f"回滚后重载配置失败，内存与磁盘可能不一致: {e}")


def _make_lazy_config_value(name: str):
    """构造延迟读取回调：运行时从当前 config 模块读取字段默认值。

    在元类生成字段时调用，返回的闭包在每次实例化时执行，
    始终从 sys.modules 取最新 config 模块，支持 reload_settings() 热重载。

    Args:
        name: 配置常量名（如 "LLM_MODEL"）
    """
    return lambda: getattr(
        sys.modules.get("config") or __import__("config"), name
    )


class _SettingsMeta(type(BaseSettings)):
    """元类：自动从 config.py 发现 UPPER_CASE 常量并生成对应字段。

    这样就不用手动为每个字段写一遍 Field(default_factory=lambda: default_config.XXX)。
    仅保留那些有 @field_validator 的字段显式声明即可。

    设计原则：
    - config.py 是默认值的唯一真实来源（Single Source of Truth）
    - 所有 UPPER_CASE 常量自动映射为同名的 lower_case 字段
    - 除 CONFIG_PRESETS 外，所有纯 UPPER_CASE + 下划线命名的常量都是配置字段
    """
    _SKIP_NAMES = frozenset({"CONFIG_PRESETS"})

    def __new__(mcs, name, bases, namespace, **kwargs):
        existing_fields = set(namespace.get("__annotations__", {}))
        annotations = namespace.setdefault("__annotations__", {})

        # 迭代模块 __dict__ 的键（即 UPPER_CASE 常量名，sorted 保持与 dir() 相同的顺序），
        # 相比 dir()，__dict__ 迭代元素的类型基于pyright 可明确推断为 str
        for const_name in sorted(default_config.__dict__):
            if const_name.startswith("_") or const_name in mcs._SKIP_NAMES:
                continue
            field_name = const_name.lower()
            if field_name in existing_fields:
                continue
            if not const_name.isupper() and const_name not in ("onebot_access_token", "onebot_secret"):
                continue

            # 运行时从 sys.modules 获取当前 config 模块（支持热重载）
            # 不捕获 default_config 引用在闭包中，避免 reload_settings() 后引用旧模块。
            # 通过工厂函数（参数显式标注 str）生成回调，规避基于pyright
            # 对「lambda 默认参数捕获循环变量」的类型推断问题。
            annotations[field_name] = type(getattr(default_config, const_name))
            namespace[field_name] = Field(
                default_factory=_make_lazy_config_value(const_name)
            )

        return super().__new__(mcs, name, bases, namespace, **kwargs)


class Settings(BaseSettings, metaclass=_SettingsMeta):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(f"Settings has no attribute '{name}'")

    # ==================== 字段验证器 ====================
    # 以下字段有 @field_validator，需要显式声明以配合验证器逻辑。
    # 要保持 Any 类型（防止 EnvSettingsSource 做 JSON 解析），
    # 但默认值来自 config.py（单一真实来源）。
    admin_ids: Any = Field(default_factory=lambda: default_config.ADMIN_IDS)
    allowed_group_ids: Any = Field(default_factory=lambda: default_config.ALLOWED_GROUP_IDS)
    allowed_friend_ids: Any = Field(default_factory=lambda: default_config.ALLOWED_FRIEND_IDS)
    command_sep: Any = None
    command_start: Any = Field(default_factory=lambda: default_config.COMMAND_START)
    blacklist_user_ids: Any = None
    rag_multi_recall_topk_list: Any = Field(default_factory=lambda: default_config.RAG_MULTI_RECALL_TOPK_LIST)
    content_blacklist: Any = Field(default_factory=lambda: default_config.CONTENT_BLACKLIST)
    pii_custom_patterns: Any = None
    private_chat_list_mode: str = "whitelist"
    onebot_access_token: str = ""
    onebot_secret: str = ""

    # ==================== 字段验证器 ====================
    @field_validator("admin_ids", mode="before")
    @classmethod
    def parse_admin_ids(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return []
        if isinstance(v, int):
            return [v]
        if isinstance(v, str):
            parts = [p.strip() for p in v.split(",") if p.strip()]
            return [int(p) for p in parts]
        return v

    @field_validator("allowed_group_ids", "allowed_friend_ids", mode="before")
    @classmethod
    def parse_id_set(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return set()
        if isinstance(v, str):
            parts = [p.strip() for p in v.split(",") if p.strip()]
            return {int(p) for p in parts}
        return v

    @field_validator("command_start", "command_sep", mode="before")
    @classmethod
    def parse_command_set(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return set()
        if isinstance(v, str):
            parts = [p.strip() for p in v.split(",") if p.strip()]
            return set(parts)
        return v

    @field_validator("blacklist_user_ids", mode="before")
    @classmethod
    def parse_blacklist_user_ids(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return []
        if isinstance(v, int):
            return [v]
        if isinstance(v, str):
            parts = [p.strip() for p in v.split(",") if p.strip()]
            return [int(p) for p in parts]
        return v

    @field_validator("rag_multi_recall_topk_list", mode="before")
    @classmethod
    def parse_int_list(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return []
        if isinstance(v, str):
            parts = [p.strip() for p in v.split(",") if p.strip()]
            return [int(p) for p in parts]
        return v

    @field_validator("content_blacklist", mode="before")
    @classmethod
    def parse_string_list(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return []
        if isinstance(v, str):
            return [p.strip() for p in v.split(",") if p.strip()]
        return v

    @field_validator("pii_custom_patterns", mode="before")
    @classmethod
    def parse_pii_custom_patterns(cls, v: Any) -> Any:
        if v is None:
            return []
        if isinstance(v, str):
            try:
                parsed = json.loads(v)
                if isinstance(parsed, list):
                    return parsed
            except json.JSONDecodeError:
                pass
            logger.warning("PII_CUSTOM_PATTERNS 环境变量格式错误，应为 JSON 数组")
            return []
        return None

    @field_validator("private_chat_list_mode", mode="before")
    @classmethod
    def normalize_private_chat_list_mode(cls, v: Any) -> str:
        if isinstance(v, str):
            v = v.strip().lower()
        if v not in ("whitelist", "blacklist"):
            v = "whitelist"
        return v


# ==================== 配置代理实现 ====================
_current_settings: Settings | None = None

def _create_settings() -> Settings:
    """创建 Settings 实例，通过临时环境变量注入。

    优先级（与 .env.example 声明一致，高→低）：
    系统环境变量 > .env > settings.json > config.py 默认值。

    pydantic-settings 读取 os.environ 的优先级高于 .env 文件，
    因此将 .env 与 settings.json 的值注入 os.environ；
    但注入时不覆盖真实系统环境变量，保证系统 env 始终优先。
    """
    env_vars = dotenv_values(".env")
    json_overrides = _load_json_overrides()

    # 收集所有需要注入 os.environ 的变量（.env 优先，JSON 补充；均不覆盖已有系统环境变量）
    overridden_env: dict = {}
    inject_env: dict = {}

    # 第一步：从 .env 收集（跳过系统环境变量已存在的键，保证 系统 env > .env）
    for env_key, env_val in env_vars.items():
        if env_key not in os.environ:
            inject_env[env_key] = env_val

    # 第二步：从 JSON 收集（仅补充 .env 与系统环境变量都没有的）
    for key, value in json_overrides.items():
        env_key = key.upper()
        if env_key not in env_vars and env_key not in os.environ:
            field = Settings.model_fields.get(key)
            if (
                field is not None
                and field.annotation is not Any
                and isinstance(value, (list, set, tuple))
            ):
                # 复杂类型字段（自动映射的 list/set/tuple）：注入 JSON 文本，
                # 由 pydantic-settings 反序列化，避免逗号拼接导致解析崩溃
                env_val = json.dumps(list(value))
            elif isinstance(value, (list, set, tuple)):
                # Any 字段（带 before validator）：保持逗号字符串，由 validator 解析
                env_val = ",".join(str(v) for v in value)
            else:
                env_val = str(value)
            inject_env[env_key] = env_val

    # 保存原始值并注入
    for env_key, env_val in inject_env.items():
        overridden_env[env_key] = os.environ.get(env_key)
        os.environ[env_key] = env_val

    try:
        settings = Settings()
    finally:
        for env_key, original_val in overridden_env.items():
            if original_val is None:
                os.environ.pop(env_key, None)
            else:
                os.environ[env_key] = original_val

    return settings

def get_settings() -> Settings:
    global _current_settings
    if _current_settings is None:
        _current_settings = _create_settings()
    return _current_settings

# ==================== 热重载 ====================
def get_config_diff_summary(old_settings: Settings | None, new_settings: Settings) -> dict:
    if old_settings is None:
        return {"changed": {}, "restart_needed": [], "hot_reloaded": []}
    changed = {}
    restart_needed = []
    hot_reloaded = []
    for field_name in Settings.model_fields:
        old_val = getattr(old_settings, field_name)
        new_val = getattr(new_settings, field_name)
        if old_val != new_val:
            changed[field_name] = (old_val, new_val)
            if field_name in RESTART_REQUIRED_FIELDS:
                restart_needed.append(field_name)
            else:
                hot_reloaded.append(field_name)
    return {
        "changed": changed,
        "restart_needed": restart_needed,
        "hot_reloaded": hot_reloaded,
    }

class ConfigIssue:
    def __init__(self, level: str, field: str, message: str, suggestion: str = ""):
        self.level = level
        self.field = field
        self.message = message
        self.suggestion = suggestion


@dataclass(frozen=True)
class _ValidationRule:
    """单条数据驱动校验规则。

    condition 返回 True 表示触发问题；message/suggestion 可为常量字符串，
    或接收 config_obj 返回动态文案（需要引用当前配置值时用 callable）。
    """
    field: str                                        # 展示用字段名（与配置常量一致，可为多个用 / 分隔）
    level: str                                        # error / warning
    condition: Callable[[Any], bool]
    message: str | Callable[[Any], str]
    suggestion: str | Callable[[Any], str] = ""


def _evaluate_rule(rule: _ValidationRule, config_obj) -> ConfigIssue | None:
    """评估单条规则：条件未命中返回 None，命中则构造 ConfigIssue。"""
    if not rule.condition(config_obj):
        return None
    message = rule.message(config_obj) if callable(rule.message) else rule.message
    suggestion = rule.suggestion(config_obj) if callable(rule.suggestion) else rule.suggestion
    return ConfigIssue(rule.level, rule.field, message, suggestion or "")


# 数据驱动校验注册表：与元类自动映射的"字段自动"形成对应，
# 新配置常量的校验只需在此追加一条规则，无需修改 validate_config 主体。
_VALIDATION_RULES: tuple[_ValidationRule, ...] = (
    _ValidationRule(
        field="ADMIN_IDS",
        level="error",
        condition=lambda c: not c.admin_ids or c.admin_ids == [987654321],
        message="管理员QQ列表为空或仍为默认值 [987654321]",
        suggestion="请在 .env 或 settings.json 中设置 ADMIN_IDS",
    ),
    _ValidationRule(
        field="LLM_API_KEY",
        level="error",
        condition=lambda c: c.llm_api_key in ("sk-XXX", "your_api_key", ""),
        message="LLM API Key 未设置或为占位符",
    ),
    _ValidationRule(
        field="DASHSCOPE_API_KEY",
        level="error",
        condition=lambda c: c.enable_long_term_memory and c.dashscope_api_key in ("sk-XXXXXX", ""),
        message="启用了长期记忆但未设置有效的 DASHSCOPE_API_KEY",
    ),
    _ValidationRule(
        field="ALLOWED_GROUP_IDS / ALLOWED_FRIEND_IDS",
        level="warning",
        condition=lambda c: (
            not c.allowed_group_ids and not c.allowed_friend_ids
            and c.private_chat_list_mode != "blacklist"
        ),
        message="群和好友名单均为空，机器人将不响应任何消息",
    ),
    _ValidationRule(
        field="CONTEXT_MAX_TURNS",
        level="warning",
        condition=lambda c: c.context_max_turns > 20,
        message=lambda c: f"上下文轮数设置为 {c.context_max_turns}，可能消耗过多 token",
    ),
    _ValidationRule(
        field="AGENT_MAX_ITERATIONS",
        level="warning",
        condition=lambda c: c.agent_max_iterations > 30,
        message=lambda c: f"Agent 最大迭代次数为 {c.agent_max_iterations}，过高可能导致死循环",
    ),
    _ValidationRule(
        field="RERANK_API_KEY",
        level="warning",
        condition=lambda c: c.rag_enable_rerank and not c.rerank_api_key,
        message="启用了重排序但未设置 RERANK_API_KEY",
    ),
    _ValidationRule(
        field="ALIYUN_IQS_API_KEY",
        level="warning",
        condition=lambda c: (
            c.enable_web_search and c.web_search_api_type == "aliyun_iqs"
            and (not c.aliyun_iqs_api_key or c.aliyun_iqs_api_key == "your-aliyun-iqs-api-key")
        ),
        message="使用阿里云 IQS 搜索但未配置有效的 API Key",
    ),
    _ValidationRule(
        field="POKE_RESPONSE_MODE",
        level="warning",
        condition=lambda c: (
            c.poke_response_enable
            and c.poke_response_mode not in ("poke_back", "reply_message")
        ),
        message=lambda c: f"未知的响应模式 '{c.poke_response_mode}'",
    ),
    _ValidationRule(
        field="AUDIT_SUSPICIOUS_ACTION",
        level="warning",
        condition=lambda c: c.audit_suspicious_action not in ("reject", "warn"),
        message=lambda c: f"未知的审核疑似动作 '{c.audit_suspicious_action}'",
    ),
    _ValidationRule(
        field="ROUTING_FALLBACK_ACTION",
        level="warning",
        condition=lambda c: c.routing_fallback_action not in ("safe", "block", "inject"),
        message=lambda c: f"未知的路由降级动作 '{c.routing_fallback_action}'",
    ),
    _ValidationRule(
        field="MEMORY_BACKEND",
        level="warning",
        condition=lambda c: c.memory_backend not in ("file", "chromadb"),
        message=lambda c: f"未知的记忆后端 '{c.memory_backend}'，可选: file, chromadb",
    ),
    _ValidationRule(
        field="IMAGE_CAPTION_PROVIDER",
        level="warning",
        condition=lambda c: c.image_caption_provider not in ("mock", "aliyun", "baidu", "custom"),
        message=lambda c: f"未知的图像描述提供商 '{c.image_caption_provider}'，可选: mock, aliyun, baidu, custom",
    ),
    _ValidationRule(
        field="WEB_SEARCH_API_TYPE",
        level="warning",
        condition=lambda c: c.web_search_api_type not in ("aliyun_iqs", "duckduckgo", "brave", "tavily"),
        message=lambda c: f"未知的搜索引擎 '{c.web_search_api_type}'，可选: aliyun_iqs, duckduckgo, brave, tavily",
    ),
    _ValidationRule(
        field="AI_RETRIEVAL_MODEL",
        level="warning",
        condition=lambda c: (
            c.enable_ai_retrieval
            and not (c.ai_retrieval_model or "").strip()
        ),
        message="启用了 AI 驱动检索但 AI_RETRIEVAL_MODEL 为空，检索计划将降级为原始查询",
        suggestion="请设置 AI_RETRIEVAL_MODEL（如 deepseek-v4-flash）",
    ),
    _ValidationRule(
        field="BRAVE_SEARCH_API_KEY / TAVILY_API_KEY",
        level="warning",
        condition=lambda c: (
            c.enable_web_search
            and (
                (c.web_search_api_type == "brave" and not (c.brave_search_api_key or "").strip())
                or (c.web_search_api_type == "tavily" and not (c.tavily_api_key or "").strip())
            )
        ),
        message="使用 Brave/Tavily 搜索但未配置对应的 API Key，搜索将失败",
        suggestion="WEB_SEARCH_API_TYPE=brave 时设置 BRAVE_SEARCH_API_KEY；=tavily 时设置 TAVILY_API_KEY",
    ),
    _ValidationRule(
        field="AGENT_TOOL_TIMEOUT",
        level="warning",
        condition=lambda c: c.agent_tool_timeout <= 0,
        message=lambda c: f"Agent 工具超时设置为 {c.agent_tool_timeout}，所有工具调用将立即超时失败",
        suggestion="请设置为正数（如 30）",
    ),
    _ValidationRule(
        field="RATELIMIT_WINDOW / GLOBAL_RATELIMIT_WINDOW",
        level="warning",
        condition=lambda c: (
            c.enable_ratelimit and (c.ratelimit_window <= 0 or c.ratelimit_max_requests <= 0)
        ) or (
            c.global_ratelimit_enable
            and (c.global_ratelimit_window <= 0 or c.global_ratelimit_requests <= 0)
        ),
        message="限流参数非正：窗口 ≤ 0 会被钳制回退到 60 秒；最大请求数 ≤ 0 表示不限制，"
                "限流实际未生效或行为与预期不符",
        suggestion="请设置正数的限流窗口与最大请求数",
    ),
)


def validate_config(config_obj) -> list[ConfigIssue]:
    """校验配置并返回问题列表（数据驱动：规则集中在 _VALIDATION_RULES）。

    CONFIG_PRESET 依赖环境变量且分支互斥（info/warning），非字段校验，保留内联。
    """
    issues = []

    # CONFIG_PRESET 通知
    preset_name = os.environ.get("CONFIG_PRESET", "").strip().lower()
    if preset_name:
        import config as default_config_module
        presets = getattr(default_config_module, "CONFIG_PRESETS", {})
        preset = presets.get(preset_name)
        if preset:
            scenario = preset.get("scenario", preset_name)
            desc = preset.get("description", "")
            issues.append(ConfigIssue("info", "CONFIG_PRESET",
                f"当前预设: {preset_name} ({scenario})",
                f"手动调整下方配置以覆盖预设值。{desc}"))
        else:
            issues.append(ConfigIssue("warning", "CONFIG_PRESET",
                f"未知的预设 '{preset_name}'，可用预设: {', '.join(presets.keys())}"))

    for rule in _VALIDATION_RULES:
        issue = _evaluate_rule(rule, config_obj)
        if issue is not None:
            issues.append(issue)
    return issues

def print_validation_result(issues: list[ConfigIssue]):
    if not issues:
        logger.success("配置校验通过，无异常")
        return
    error_count = sum(1 for i in issues if i.level == "error")
    warn_count = sum(1 for i in issues if i.level == "warning")
    info_count = sum(1 for i in issues if i.level == "info")
    logger.info(f"配置校验完成: {error_count} 错误, {warn_count} 警告, {info_count} 提示")
    for issue in issues:
        msg = f"[{issue.level.upper()}] {issue.field}: {issue.message}"
        if issue.suggestion:
            msg += f" → {issue.suggestion}"
        if issue.level == "error":
            logger.error(msg)
        elif issue.level == "warning":
            logger.warning(msg)
        else:
            logger.info(msg)
    if error_count > 0:
        logger.warning("存在致命配置错误，部分功能可能无法正常工作")

def validate_current_config():
    try:
        issues = validate_config(config)
        print_validation_result(issues)
        return issues
    except Exception as e:
        logger.error(f"配置校验异常: {e}")
        return []

def reload_settings() -> list[ConfigIssue]:
    global _current_settings
    # 互斥：reload 会临时改写 os.environ + importlib.reload(default_config)，
    # 与 WebUI 线程池重载 / 事件循环内 auto_blacklist 等同步调用串行化
    with _reload_lock:
        import importlib
        old_settings = _current_settings
        importlib.reload(default_config)
        _current_settings = _create_settings()
        logger.success("配置已从文件重新加载（含 settings.json）")
        if old_settings is not None:
            diff = get_config_diff_summary(old_settings, _current_settings)
            if diff["changed"]:
                logger.success(f"共 {len(diff['changed'])} 项配置发生变更")
                logger.success(f"✅ 已热重载: {', '.join(diff['hot_reloaded']) if diff['hot_reloaded'] else '无'}")
                if diff["restart_needed"]:
                    logger.warning(f"⚠️ 需要重启才能生效的字段: {', '.join(diff['restart_needed'])}")
    return validate_current_config()

class _ConfigProxy:
    def __getattr__(self, name: str) -> Any:
        return getattr(get_settings(), name)
    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError(f"Config is read-only, cannot set {name}")
    def __dir__(self) -> list:
        return dir(get_settings())

config = _ConfigProxy()
