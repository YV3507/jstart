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
from base.identity import normalize_user_id
from config.field_registry import (
    DEFAULT_FIELD_NAMES,
    FIELD_VISIBILITY,  # 亦被 webui/api/config.py 经本模块重导出
    HIDDEN_FIELDS,
    NUMERIC_LIST_FIELDS,
    READ_ONLY_FIELDS,
    READ_WRITE_FIELDS,  # 亦被 webui/api/config.py 经本模块重导出
    RESTART_REQUIRED_FIELDS,
    WRITABLE_FIELDS,
    WRITE_ONLY_FIELDS,  # 亦被 webui/api/config.py 经本模块重导出
    sync_webui_editable_fields,
)
from utils.infra.logger import logger

# -------------------- JSON 存储路径（统一在 config 目录） --------------------
SETTINGS_JSON_PATH = Path(__file__).parent / "settings.json"

# 热重载/环境变量注入互斥锁：reload_settings 会临时改写进程级 os.environ，
# 且内部执行 importlib.reload(default_config)，必须串行化避免并发污染。
_reload_lock = threading.Lock()

# INT/FLOAT 字段名集合缓存：字段名集合在热重载时不变（仅值变化），可安全缓存。
_INT_FLOAT_CACHE: tuple[set[str], set[str]] | None = None


def get_numeric_type_sets() -> tuple[set[str], set[str]]:
    """从 Settings.model_fields 注解派生 (INT_FIELDS, FLOAT_FIELDS)。

    注解类型即 Pydantic 字段目标类型，是类型转换的唯一权威。
    字段名集合在热重载时不变（仅值变化），故结果可安全缓存。
    """
    global _INT_FLOAT_CACHE
    if _INT_FLOAT_CACHE is not None:
        return _INT_FLOAT_CACHE
    int_fields: set[str] = set()
    float_fields: set[str] = set()
    try:
        for name, field in Settings.model_fields.items():
            ann = field.annotation
            if ann is int:
                int_fields.add(name)
            elif ann is float:
                float_fields.add(name)
    except Exception:
        pass
    _INT_FLOAT_CACHE = (int_fields, float_fields)
    return _INT_FLOAT_CACHE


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
        # 列表字段可能含平台命名空间 ID（如 qqbot:g:<openid>）：纯数字转 int
        # 兼容旧配置，其余保留命名空间字符串，避免 int() 失败拖垮整个 settings.json。
        if isinstance(value, list):
            return [_parse_user_id_part(str(v)) for v in value if v is not None]
        if isinstance(value, str):
            parts = [p.strip() for p in value.split(",") if p.strip()]
            return [_parse_user_id_part(p) for p in parts]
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
            if k not in WRITABLE_FIELDS:
                continue
            try:
                result[k] = _convert_value_type(k, v)
            except (TypeError, ValueError) as e:
                # 单个字段坏值不应让整个 settings.json 被丢弃（否则开关类配置
                # 会静默回落到 .env/默认值，例如 qqbot_enable 无法生效）。
                logger.warning(f"settings.json 字段 {k} 类型转换失败，已忽略: {e}")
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
    """元类：自动从字段模块发现配置常量并生成对应字段。

    这样就不用手动为每个字段写一遍 Field(default_factory=lambda: default_config.XXX)。
    仅保留那些有 @field_validator 的字段显式声明即可。

    设计原则：
    - config/fields/*.py 是默认值的唯一真实来源（Single Source of Truth）
    - 配置字段全集由 field_registry.DEFAULT_FIELD_NAMES 提供（遍历字段模块
      命名空间收集，含 UPPER_CASE 常量与 OneBot 小写令牌名），元类不再
      启发式扫描 config 包命名空间，也无需黑名单
    """

    def __new__(mcs, name, bases, namespace, **kwargs):
        existing_fields = set(namespace.get("__annotations__", {}))
        annotations = namespace.setdefault("__annotations__", {})

        # 迭代字段全集（sorted 保证与旧的 config.__dict__ 扫描相同的确定性顺序）
        for const_name in sorted(DEFAULT_FIELD_NAMES):
            field_name = const_name.lower()
            if field_name in existing_fields:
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


def _parse_user_id_part(part: str) -> int | str:
    """配置里的用户 ID：纯数字转 int（兼容旧配置），其余保留命名空间字符串。"""
    try:
        return int(part)
    except ValueError:
        return normalize_user_id(part)


class Settings(BaseSettings, metaclass=_SettingsMeta):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(f"Settings has no attribute '{name}'")

    # ==================== 字段验证器 ====================
    # 以下字段有 @field_validator，需要显式声明以配合验证器逻辑。
    # 默认值一律来自 config/fields/*.py（单一真实来源），
    # 保持 Any 类型（防止 EnvSettingsSource 做 JSON 解析）。
    admin_ids: Any = Field(default_factory=lambda: default_config.ADMIN_IDS)
    allowed_group_ids: Any = Field(default_factory=lambda: default_config.ALLOWED_GROUP_IDS)
    allowed_friend_ids: Any = Field(default_factory=lambda: default_config.ALLOWED_FRIEND_IDS)
    command_sep: Any = Field(default_factory=lambda: default_config.COMMAND_SEP)
    command_start: Any = Field(default_factory=lambda: default_config.COMMAND_START)
    blacklist_user_ids: Any = Field(default_factory=lambda: default_config.BLACKLIST_USER_IDS)
    rag_multi_recall_topk_list: Any = Field(default_factory=lambda: default_config.RAG_MULTI_RECALL_TOPK_LIST)
    content_blacklist: Any = Field(default_factory=lambda: default_config.CONTENT_BLACKLIST)
    pii_custom_patterns: Any = Field(default_factory=lambda: default_config.PII_CUSTOM_PATTERNS)
    private_chat_list_mode: str = Field(default_factory=lambda: default_config.PRIVATE_CHAT_LIST_MODE)
    onebot_access_token: str = Field(default_factory=lambda: default_config.onebot_access_token)
    onebot_secret: str = Field(default_factory=lambda: default_config.onebot_secret)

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
            return [_parse_user_id_part(p) for p in parts]
        return v

    @field_validator("allowed_group_ids", "allowed_friend_ids", mode="before")
    @classmethod
    def parse_id_set(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return set()
        if isinstance(v, str):
            parts = [p.strip() for p in v.split(",") if p.strip()]
            return {_parse_user_id_part(p) for p in parts}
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
            return [_parse_user_id_part(p) for p in parts]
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
        # 非 None 且非 str（如 settings.json / 默认常量提供的 list）：原样返回
        return v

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
    # 派生可见性/可写字段集合（幂等）——必须先于 _load_json_overrides()，
    # 否则 settings.json 中的值会被空白的 WRITABLE_FIELDS 静默过滤。
    sync_webui_editable_fields()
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
    """获取全局 Settings 单例（懒加载）。"""
    global _current_settings
    if _current_settings is None:
        _current_settings = _create_settings()
    return _current_settings

# ==================== 热重载 ====================
def get_config_diff_summary(old_settings: Settings | None, new_settings: Settings) -> dict:
    """对比新旧 Settings，汇总变更字段并区分"需重启"与"可热重载"。

    Args:
        old_settings: 变更前的 Settings；None 表示首次加载（无差异可比）
        new_settings: 变更后的 Settings

    Returns:
        形如 {"changed": {字段: (旧值, 新值)}, "restart_needed": [...], "hot_reloaded": [...]} 的摘要字典
    """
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
    """单条配置校验问题（错误/警告/提示），供日志输出与 WebUI 展示。"""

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
        condition=lambda c: (
            c.enable_long_term_memory
            and c.memory_backend == "chromadb"
            and c.dashscope_api_key in ("sk-XXXXXX", "")
        ),
        message="启用了 ChromaDB 记忆后端但未设置有效的 DASHSCOPE_API_KEY",
        suggestion="MEMORY_BACKEND=chromadb 时必须配置 DASHSCOPE_API_KEY（文件后端无需嵌入密钥）",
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

    CONFIG_PRESET 通知（info）与硬件感知检查（warning）依赖环境变量/系统资源，
    非字段校验，保留内联。
    """
    issues = []

    # CONFIG_PRESET 通知（默认预设 full，与 config/__init__.py 的默认值保持一致）
    preset_name = os.environ.get("CONFIG_PRESET", "full").strip().lower()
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

    # 硬件感知（调参稳定性）：full 预设 + 物理内存明显不足 → 提示切换更省档位。
    # 低配机器误用满配置是最常见的"启动即卡 / 静默降级"诱因，属系统级检查，保留内联。
    if preset_name == "full":
        try:
            import psutil
            total_mb = psutil.virtual_memory().total / (1024 * 1024)
            if total_mb < 2000:
                issues.append(ConfigIssue(
                    "warning", "CONFIG_PRESET / 系统资源",
                    f"预设 full 需要较高资源，检测到物理内存约 {total_mb:.0f} MB",
                    "低配机器建议设置 CONFIG_PRESET=balanced 或 minimal（修改后需重启生效）",
                ))
        except Exception:
            pass  # 内存检测失败不影响其余校验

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


def validate_field_visibility() -> list[tuple[str, str]]:
    """校验所有 Settings 字段的可见性分类。返回 [(level, message), ...]。

    缺失字段（不在 FIELD_VISIBILITY 中）视为隐式 read_write。
    """
    results = []
    try:
        settings_fields = set(Settings.model_fields.keys())
        settings_fields.discard("model_config")
        classified = set(FIELD_VISIBILITY.keys())

        extra = classified - settings_fields

        if extra:
            results.append(("error",
                f"FIELD_VISIBILITY 包含 {len(extra)} 个不在 Settings 中的字段: "
                + ", ".join(sorted(extra))
            ))
        rw_count = len(READ_WRITE_FIELDS)
        if not extra:
            results.append(("success",
                f"字段分类校验通过: {len(settings_fields)} 字段 "
                f"(rw={rw_count} wo={len(WRITE_ONLY_FIELDS)} "
                f"ro={len(READ_ONLY_FIELDS)} h={len(HIDDEN_FIELDS)})"
            ))
    except Exception:
        pass
    return results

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
    """只读配置代理：config.xxx 等价于 get_settings().xxx。

    每次属性访问实时委托给全局 Settings 单例，热重载后自动指向新实例；
    禁止写入，写入时抛 AttributeError。
    """
    def __getattr__(self, name: str) -> Any:
        return getattr(get_settings(), name)
    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError(f"Config is read-only, cannot set {name}")
    def __dir__(self) -> list:
        return dir(get_settings())

config = _ConfigProxy()
