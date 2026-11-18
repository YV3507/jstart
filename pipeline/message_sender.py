# pipeline/message_sender.py
"""
消息发送模块

职责：
  将 LLM 生成的回复文本发送到目标平台。
  通过策略模式 + 模板方法将协议相关的发送逻辑与通用编排逻辑分离。

设计：
  - _BaseSendStrategy：模板方法基类（通用编排逻辑）
  - _ProtocolSendStrategy：协议前置模式的发送实现（使用 BotProtocol）
  - MessageSender：通用编排器（段解析、转发决策、meme 计数）
"""

import asyncio
import random
import re
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from base.config_view_base import get_config_view
from core.config_view import ContextConfig
from utils.infra.errors import RateLimitExceeded
from utils.infra.logger import logger
from utils.media.generated_images import get_generated_image_path
from utils.text.meme_utils import (
    get_container_path,
    resolve_meme_tag,
    split_meme_segments,
)
from utils.text.mermaid_renderer import _MERMAID_TAG_RE, get_mermaid_image_path

# 保留该导入：tests/pipeline/test_message_sender.py 有 24 处
# @patch("pipeline.message_sender.log_sent_message") 以此为补丁目标
from utils.text.text_utils import log_sent_message  # noqa: F401 — 测试补丁目标
from utils.throttle.throttle import wait_for_send_capacity

if TYPE_CHECKING:
    from base.bot_protocol import BotProtocol
    from base.message import OutgoingMessage


def _get_cfg() -> ContextConfig:
    return get_config_view(ContextConfig)


SendFunc = Callable[..., Awaitable[None]]

# AI 生成图片标签（与表情包体系解耦）：[图片:<12位id>]
_GEN_IMAGE_TAG_RE = re.compile(r"\[图片:([0-9a-f]{12})\]")


def _split_generated_image_tags(reply: str) -> list[dict]:
    """把 ``[图片:<id>]`` 拆成独立段，其余文本仍按表情标签切分。

    生成图片走自己的标签命名空间，不复用 ``[表情:...]``，避免与表情包
    回退链（本地图片/商城/小黄豆/emoji）耦合。
    """
    segments: list[dict] = []
    pos = 0
    for match in _GEN_IMAGE_TAG_RE.finditer(reply):
        if match.start() > pos:
            segments.extend(split_meme_segments(reply[pos:match.start()]))
        segments.append({"type": "gen_image", "content": match.group(1)})
        pos = match.end()
    if pos < len(reply):
        segments.extend(split_meme_segments(reply[pos:]))
    return segments


# ════════════════════════════════════════════════════════════
# 共享辅助函数
# ════════════════════════════════════════════════════════════

def _merge_consecutive_text_segments(resolved: list) -> list:
    """将解析后的段中连续的文本段合并为一段。"""
    merged = []
    for seg in resolved:
        if seg["type"] == "text" and merged and merged[-1]["type"] == "text":
            merged[-1]["content"] += "\n" + seg["content"]
        else:
            merged.append(dict(seg))
    return merged


def _chunk_text(text: str, max_length: int) -> list[str]:
    """将长文本按最大长度切分。"""
    if len(text) <= max_length:
        return [text]
    return [text[i:i + max_length] for i in range(0, len(text), max_length)]


# ════════════════════════════════════════════════════════════
# 策略基类（模板方法模式）
# ════════════════════════════════════════════════════════════

class _BaseSendStrategy(ABC):
    """
    协议相关的发送策略基类 — 模板方法模式。

    职责：
      - send_segments / send_as_forward 的通用编排逻辑（不可变部分）
      - 迭代、分块、退避、降级等共性行为
      - 将平台相关的段构造与发送交给子类实现（可变部分）

    子类只需实现：
      - _do_send_segment(seg, is_first, send_func)  — 发送单个段
      - _do_send_forward(resolved, is_parallel)      — 发送合并转发
    """

    @property
    @abstractmethod
    def self_id(self) -> str: ...

    @property
    @abstractmethod
    def _is_group(self) -> bool: ...

    @property
    @abstractmethod
    def _user_id(self) -> int: ...

    @property
    @abstractmethod
    def _message_id(self) -> int: ...

    @property
    @abstractmethod
    def _bot_nickname(self) -> str: ...

    # ── 段发送（子类实现） ──────────────────────────────────────

    @abstractmethod
    async def _do_send_segment(self, seg: dict, is_first: bool, send_func: SendFunc | None = None) -> bool:
        """
        发送一个解析后的段。

        子类需处理 text / image / mface / face 四种类型，
        并按平台 API 构造对应的消息对象发送。
        错误处理（含重试）由子类自行决定。

        Returns:
            True 发送成功；False 重试后仍失败。
        """
        ...

    # ── 合并转发（子类实现） ────────────────────────────────────

    @abstractmethod
    async def _do_send_forward(self, resolved: list, is_parallel: bool) -> bool:
        """
        构造并发送合并转发消息。

        Returns:
            True 表示发送成功，False 表示应降级为分段发送。
        """
        ...

    async def _try_text_card(self, resolved: list, is_parallel: bool) -> bool:
        """合并转发不可用时的降级：把长文本渲染为图片卡片发送。

        默认不支持（返回 False），由具体协议策略覆写。
        """
        return False

    # ── 分段发送模板方法 ──────────────────────────────────────

    async def send_segments(
        self, resolved: list, send_func: SendFunc | None, is_parallel: bool,
        original_reply: str = "", quote_msg_id: str | int | None = None,
    ) -> bool:
        """
        将解析后的段逐条发送（含段间退避）。

        模板方法：
          1. 合并连续文本段
          2. 遍历段，段间随机休眠 0.3~1.5s（模拟真人打字停顿，依据成人平均打字速度 40~55 WPM）
          3. 委托 _do_send_segment 发送每个段

        Args:
            quote_msg_id: 可选，首段引用的消息 ID（agent-only 的 send_reply 使用）。

        Returns:
            True 全部段发送成功；False 存在段重试后仍失败。
        """
        if not resolved:
            logger.warning("send_segments: 解析后无有效段，无内容可发送")
            return False
        merged = _merge_consecutive_text_segments(resolved)
        all_ok = True
        for idx, seg in enumerate(merged):
            if idx > 0:
                await asyncio.sleep(random.uniform(0.3, 1.5))
            is_first = (idx == 0 and is_parallel)
            quote = quote_msg_id if idx == 0 else None
            try:
                ok = await self._do_send_segment(seg, is_first, send_func, quote)
                if not ok:
                    all_ok = False
            except Exception:
                all_ok = False
                logger.exception(f"发送段失败 (type={seg.get('type')})")
        return all_ok

    # ── 合并转发模板方法 ──────────────────────────────────────

    async def send_as_forward(
        self, resolved: list, send_func: SendFunc | None, is_parallel: bool,
    ) -> bool:
        """
        尝试合并转发，失败时降级为分段发送。

        模板方法：
          1. 委托 _do_send_forward 尝试合并转发
          2. 返回 False 或抛异常时降级为分段发送

        Returns:
            True 发送成功（合并转发或降级分段全部成功）；False 全部失败。
        """
        try:
            success = await self._do_send_forward(resolved, is_parallel)
        except Exception:
            logger.warning("合并转发失败，降级为分段发送")
            success = False
        if success:
            return True
        # 协议不支持合并转发时，优先尝试「文字卡片」降级（长文本渲染为图片），
        # 避免把超长回复拆成多条消息刷屏。
        if await self._try_text_card(resolved, is_parallel):
            return True
        return await self.send_segments(resolved, send_func, is_parallel)


# ════════════════════════════════════════════════════════════
# 协议前置模式实现（BotProtocol）
# ════════════════════════════════════════════════════════════

class _ProtocolSendStrategy(_BaseSendStrategy):
    """协议前置模式的发送实现。"""

    def __init__(
        self, bot_adapter: "BotProtocol", is_group: bool,
        group_id: str | None, user_id: str, message_id: str | int,
        bot_nickname: str,
    ):
        self._bot_adapter = bot_adapter
        self._is_group_val = is_group
        self._group_id = group_id
        self._user_id_val = user_id
        self._message_id_val = message_id
        self._bot_nickname_val = bot_nickname
        # 最近一次成功发送返回的消息 ID（合并转发或分段发送），
        # 供 agent-only 的 ReplySink 等调用方构造引用/追踪信息。
        self.last_message_id: str | None = None
        # 最近一次发送失败的异常信息（重试耗尽后保留），供调用方区分
        # 「已尝试但失败」与「没有可发送内容」。
        self.last_error: str | None = None

    @property
    def self_id(self) -> str:
        return self._bot_adapter.self_id

    @property
    def _is_group(self) -> bool:
        return self._is_group_val

    @property
    def _user_id(self) -> str:
        return self._user_id_val

    @property
    def _message_id(self) -> str | int:
        return self._message_id_val

    @property
    def _bot_nickname(self) -> str:
        return self._bot_nickname_val

    @property
    def _target(self) -> str:
        return str(self._group_id) if self._is_group else str(self._user_id)

    async def _send_with_retry(
        self, msg: "OutgoingMessage", seg_desc: str, reply_to: str | int | None = None,
        rate_limit_backoff: bool = True,
    ) -> bool:
        """发送消息段，失败时最多重试 2 次（指数退避）。

        两层保护：
        1. 发送前等待全局限流配额（预防）— 确保总速率不超 QQ 限制
        2. 失败后自适应退避（兜底）— 万一被限流，长退避等窗口恢复

        退避策略根据失败原因自适应：
        - send_message 返回 None（适配器吞异常 = 大概率 QQ 限流 retcode=1200）：
          长退避 15s → 30s，等 QQ 限流窗口恢复
        - 网络级异常（超时/断连等）：
          短退避 2s → 4s，瞬态错误恢复快
        - rate_limit_backoff=False（mface 等易被服务端拒绝的类型，如 NTQQ -13100）：
          None 也走短退避，快速失败进入降级，避免对永久性拒绝空等

        Returns:
            True 发送成功；False 重试 3 次后仍失败。
        """
        last_exception = None
        for attempt in range(3):
            try:
                # 发送前等全局限流配额，防止触发 QQ 服务端频率限制
                await wait_for_send_capacity()
                result = await self._bot_adapter.send_message(
                    self._target, msg,
                    is_group=self._is_group,
                    reply_to=reply_to,
                )
                if result is not None:
                    self.last_message_id = str(result)
                    return True
                # result 为 None: 适配器层吞了异常但未发出
                # 已知 OneBot 适配器日志显示为 retcode=1200（QQ 频率限制）
                raise RateLimitExceeded(
                    f"send_message returned None (type={seg_desc})"
                )
            except RateLimitExceeded as e:
                last_exception = e
                self.last_error = str(e)
                if attempt < 2:
                    if rate_limit_backoff:
                        # 长退避：适配器层出错，大概率 retcode=1200 限流
                        wait = min(15.0 * (2 ** attempt), 60.0)  # 15s, 30s
                    else:
                        # 短退避：大表情等服务端拒绝不会因等待而恢复，快速失败降级
                        wait = min(2.0 * (2 ** attempt), 15.0)  # 2s, 4s
                    logger.warning(
                        f"发送段失败 (type={seg_desc}, 第{attempt + 1}次)，"
                        f"疑似限流，{wait:.0f}秒后重试: {e}"
                    )
                    await asyncio.sleep(wait)
            except Exception as e:
                last_exception = e
                self.last_error = str(e)
                if attempt < 2:
                    # 短退避：网络瞬态错误（超时/断连等），恢复快
                    wait = min(2.0 * (2 ** attempt), 15.0)  # 2s, 4s
                    logger.warning(
                        f"发送段失败 (type={seg_desc}, 第{attempt + 1}次)，"
                        f"{wait:.0f}秒后重试: {e}"
                    )
                    await asyncio.sleep(wait)
        logger.error(f"发送段失败（已重试3次）(type={seg_desc}): {last_exception}")
        return False

    async def _do_send_segment(
        self, seg: dict, is_first: bool, send_func: SendFunc | None = None,
        quote_msg_id: str | int | None = None,
    ) -> bool:
        from base.message import OutgoingMessage, OutgoingSegment

        # 引用目标：显式 quote_msg_id 优先（agent-only 的 send_reply 引用用户消息），
        # 否则沿用并行模式首段引用触发消息的既有行为。
        reply_to = (
            quote_msg_id if quote_msg_id is not None
            else (self._message_id if is_first else None)
        )

        seg_type = seg["type"]
        seg_desc = seg_type
        if seg_type == "text":
            segments = []
            if is_first and self._user_id:
                segments.append(OutgoingSegment.at(str(self._user_id)))
                segments.append(OutgoingSegment.text(" "))
            segments.append(OutgoingSegment.text(seg["content"]))
            return await self._send_with_retry(
                OutgoingMessage(segments=segments), seg_desc, reply_to,
            )
        if seg_type == "image":
            seg_desc = f"image:{seg.get('content', '')[:30]}"
            image_data: dict = {"file": seg["content"]}
            host_path = seg.get("host_path")
            if host_path:
                # 宿主机绝对路径：部分平台（官方 QQ Bot）需要它读取本地文件，
                # 而 content 可能是容器映射路径。
                image_data["host_path"] = str(host_path)
            return await self._send_with_retry(
                OutgoingMessage(
                    segments=[OutgoingSegment(type="image", data=image_data)]
                ),
                seg_desc, reply_to,
            )
        if seg_type == "mface":
            seg_desc = f"mface:{seg.get('summary', '')}"
            ok = await self._send_with_retry(
                OutgoingMessage(segments=[OutgoingSegment.mface(
                    emoji_package_id=seg.get("emoji_package_id", ""),
                    emoji_id=seg.get("emoji_id", ""),
                    key=seg.get("key", ""),
                    summary=seg.get("summary", ""),
                )]),
                # 大表情易被服务端拒绝（如 NTQQ -13100），长退避无意义，
                # 短退避快速失败以便降级为文本
                seg_desc, reply_to, rate_limit_backoff=False,
            )
            if ok:
                return True
            # 表情属于装饰性内容：发送失败时静默跳过，不再降级成 “[表情]” 文本
            logger.debug(f"mface 发送失败，静默跳过: {seg_desc}")
            return True
        if seg_type == "face":
            seg_desc = f"face:{seg.get('id', '')}"
            ok = await self._send_with_retry(
                OutgoingMessage(segments=[OutgoingSegment.face(seg["id"])]),
                seg_desc, reply_to,
            )
            if not ok:
                # 表情发送失败同样静默跳过，避免把 “[[表情]]” 文本发给用户
                logger.debug(f"face 发送失败，静默跳过: {seg_desc}")
            return True
        return True

    async def _try_text_card(self, resolved: list, is_parallel: bool) -> bool:
        """协议不支持合并转发时，把长回复渲染为单张图片发送。

        触发条件：无合并转发能力 + 有媒体能力 + 开关开启（调用方已先按
        合并转发阈值判定，本方法不再单独设阈值，保持两种形态行为一致）。
        渲染失败/发送失败返回 False，由调用方继续分段降级。
        """
        from base.bot_protocol import CAP_SEND_FORWARD, CAP_SEND_MEDIA, supports
        from base.message import OutgoingMessage

        if supports(self._bot_adapter, CAP_SEND_FORWARD):
            return False
        if not supports(self._bot_adapter, CAP_SEND_MEDIA):
            return False
        cfg = _get_cfg()
        if not getattr(cfg, "text_image_fallback", False):
            return False
        text_len = sum(len(s["content"]) for s in resolved if s["type"] == "text")

        blocks: list[dict] = []
        for seg in resolved:
            seg_type = seg.get("type")
            if seg_type == "text":
                blocks.append({"type": "text", "content": seg["content"]})
            elif seg_type == "image":
                path = seg.get("host_path") or seg.get("content")
                if path:
                    blocks.append({"type": "image", "path": str(path)})
        if not any(block["type"] == "text" for block in blocks):
            return False

        try:
            from utils.text.text_card import render_text_card, save_card

            width = int(getattr(cfg, "text_image_width", 720) or 720)
            font_path = str(getattr(cfg, "text_image_font_path", "") or "")
            data = await asyncio.to_thread(
                render_text_card, blocks, width=width, font_path=font_path,
            )
            if not data:
                return False
            cache_dir = str(getattr(cfg, "text_image_cache_dir", "") or "data/text_card_cache")
            cache_key = "\n".join(
                str(block.get("content") or block.get("path") or "") for block in blocks
            )
            card_path = await asyncio.to_thread(
                save_card, data, cache_dir=cache_dir, key=cache_key,
            )
            if card_path is None:
                return False
            ok = await self._send_with_retry(
                OutgoingMessage.image(str(card_path)), "text-card", None,
            )
            if ok:
                logger.info(f"已降级为文字卡片发送（{text_len} 字 / {len(data)} 字节）")
            return ok
        except Exception:
            logger.warning("文字卡片渲染失败，降级为分段发送", exc_info=True)
            return False

    async def _do_send_forward(self, resolved: list, is_parallel: bool) -> bool:
        from base.bot_protocol import CAP_SEND_FORWARD, ForwardNode, supports
        from base.message import OutgoingMessage, OutgoingSegment

        # 协议不支持合并转发（如官方 QQ Bot）时直接走分段降级，避免每次
        # 都尝试后打一条误导性 warning。
        if not supports(self._bot_adapter, CAP_SEND_FORWARD):
            logger.debug("当前协议不支持合并转发，按分段发送处理")
            return False

        cfg = _get_cfg()
        MAX_LENGTH = cfg.max_message_length
        MAX_FORWARD_NODES = 50

        forward_nodes = []
        first_text_done = False

        for seg in resolved:
            seg_type = seg["type"]
            if seg_type == "text":
                for chunk in _chunk_text(seg["content"], MAX_LENGTH):
                    content = (
                        OutgoingMessage(segments=[
                            OutgoingSegment.at(str(self._user_id)),
                            OutgoingSegment.text(" " + chunk),
                        ])
                        if is_parallel and not first_text_done and self._user_id
                        else OutgoingMessage.text(chunk)
                    )
                    first_text_done = True
                    forward_nodes.append(ForwardNode(
                        name=self._bot_nickname, uin=self.self_id, content=content,
                    ))
            elif seg_type == "image":
                forward_nodes.append(ForwardNode(
                    name=self._bot_nickname, uin=self.self_id,
                    content=OutgoingMessage.image(seg["content"]),
                ))
            elif seg_type == "mface":
                forward_nodes.append(ForwardNode(
                    name=self._bot_nickname, uin=self.self_id,
                    content=OutgoingMessage(segments=[OutgoingSegment.mface(
                        emoji_package_id=seg.get("emoji_package_id", ""),
                        emoji_id=seg.get("emoji_id", ""),
                        key=seg.get("key", ""),
                        summary=seg.get("summary", ""),
                    )]),
                ))
            elif seg_type == "face":
                forward_nodes.append(ForwardNode(
                    name=self._bot_nickname, uin=self.self_id,
                    content=OutgoingMessage(segments=[OutgoingSegment.face(seg["id"])]),
                ))

        if not forward_nodes or len(forward_nodes) > MAX_FORWARD_NODES:
            return False

        result = await self._bot_adapter.send_forward(
            self._target, forward_nodes, is_group=self._is_group,
        )
        # 适配器契约：成功返回消息 ID，失败返回 None。
        # 忽略返回值会把"用户没收到回复"当作成功，导致既不降级也不记录，
        # 上层还会据此提交长期记忆（语义不一致）。
        if result is None or result is False:
            logger.warning("合并转发发送失败（适配器未返回消息 ID），降级为分段发送")
            return False
        self.last_message_id = str(result)
        return True


# ════════════════════════════════════════════════════════════
# Mermaid 缓存文件磁盘恢复
# ════════════════════════════════════════════════════════════

_MERMAID_CACHE_DIR: Path | None = None


def _get_mermaid_cache_dir() -> Path:
    """获取 mermaid 缓存目录的绝对路径。"""
    global _MERMAID_CACHE_DIR
    if _MERMAID_CACHE_DIR is None:
        from utils.text.mermaid_renderer import _resolve_cache_dir
        _MERMAID_CACHE_DIR = _resolve_cache_dir()
    return _MERMAID_CACHE_DIR


def _find_mermaid_cache_file(uuid: str) -> Path | None:
    """当内存 _cache 未命中时，尝试从磁盘扫描恢复缓存的 PNG 文件。"""
    cache_dir = _get_mermaid_cache_dir()
    png_path = cache_dir / f"{uuid}.png"
    if png_path.exists():
        from utils.text.mermaid_renderer import _restore_cache_entry
        _restore_cache_entry(uuid, str(png_path.absolute()))
        return png_path.absolute()
    return None


# ════════════════════════════════════════════════════════════
# MessageSender（通用编排器）
# ════════════════════════════════════════════════════════════

class MessageSendError(RuntimeError):
    """正常回复系统发送失败（重试耗尽），携带最后一次失败的异常信息。"""


class MessageSender:
    """
    消息发送编排器。

    职责：
      - 解析回复文本中的表情标签
      - 决定使用合并转发还是分段发送
      - 交由策略类执行协议相关的发送逻辑
    """

    def __init__(
        self, is_group: bool = False, group_id: str | None = None, user_id: str = "",
        message_id: str | int = 0, bot_nickname: str = "",
        bot_adapter: Optional["BotProtocol"] = None,
    ):
        if bot_adapter is None:
            raise ValueError("bot_adapter is required for MessageSender")
        self._strategy = _ProtocolSendStrategy(
            bot_adapter=bot_adapter, is_group=is_group,
            group_id=group_id, user_id=user_id,
            message_id=message_id, bot_nickname=bot_nickname,
        )

    @classmethod
    def from_base(
        cls, target_id: str, is_group: bool, nickname: str,
        bot_adapter: "BotProtocol", message_id: str | int | None = None,
    ) -> "MessageSender":
        """从协议前置模式参数构造 MessageSender。

        target_id 为命名空间 ID（qq:u:123 / qq:g:456 / wechat:u:wxid），
        直接透传，由适配器在发送边界拆出平台原始 ID。
        """
        return cls(
            bot_adapter=bot_adapter,
            is_group=is_group,
            group_id=target_id if is_group else None,
            user_id="" if is_group else target_id,
            message_id=message_id or 0,
            bot_nickname=nickname,
        )

    @property
    def last_message_id(self) -> str | None:
        """最近一次成功发送返回的消息 ID（合并转发或分段发送）。"""
        return self._strategy.last_message_id

    @property
    def last_error(self) -> str | None:
        """最近一次发送失败的异常信息；发送成功时为 None。"""
        return getattr(self._strategy, "last_error", None)

    async def send_reply(
        self,
        reply: str,
        send_func: SendFunc | None = None,
        current_active: int = 1,
        meme_service: Any | None = None,
        quote_msg_id: str | int | None = None,
    ) -> bool:
        """
        发送 LLM 回复。

        步骤：
          0. 将 [mermaid:UUID] 占位符转换为 [表情:mermaid:UUID] 标签
          1. 按表情标签切分回复文本
          2. 解析每个标签为实际内容（图片/表情/文本）
          3. 根据文本长度决定合并转发或分段发送
          4. 递增使用过的表情包计数

        Returns:
            True 回复已成功送达用户；False 全部段发送失败（用户未收到回复）。
            调用方（如 handlers）应据此决定是否提交记忆/Agent 历史，
            避免"用户没收到回复却已记入长期记忆"的语义不一致。
        """
        # Step 0-2: 段解析（表情包 / mermaid / 文本）与发送编排
        resolved, meme_paths = await self.prepare_segments(reply, meme_service)

        if self._should_use_forward(resolved, meme_service):
            sent = await self._strategy.send_as_forward(resolved, send_func, current_active > 1)
        else:
            sent = await self._strategy.send_segments(
                resolved, send_func, current_active > 1, reply, quote_msg_id,
            )

        await self._increment_meme_usage(meme_paths, meme_service)
        return sent

    async def prepare_segments(
        self, reply: str, meme_service: Any | None = None,
    ) -> tuple[list[dict], list[str]]:
        """把回复文本解析为可发送段（表情包 / mermaid / 文本），不发送。

        供 agent-only 的 ReplySink 等需要复用正常回复格式化的调用方使用。
        返回 ``(resolved_segments, meme_paths)``；标签无法解析时静默跳过。
        """
        # Step 0: 将 [mermaid:UUID] 转为 [表情:mermaid:UUID] 供下游切分
        reply = _MERMAID_TAG_RE.sub(r"[表情:mermaid:\1]", reply)

        # 始终按 [表情:XX] 标签切分，使 mermaid 图片标签能被下游识别；
        # [图片:<id>]（AI 生成图片）独立成段，不进入表情包解析链。
        raw_segments = _split_generated_image_tags(reply)
        return await self._resolve_and_filter_segments(raw_segments, meme_service)

    async def send_prepared_segments(
        self, resolved: list[dict], reply: str = "",
        quote_msg_id: str | int | None = None,
    ) -> bool:
        """逐段发送已解析的段（不经过合并转发 / 文字卡片降级）。"""
        return await self._strategy.send_segments(
            resolved, None, False, reply, quote_msg_id,
        )

    def _should_use_forward(self, resolved: list, meme_service: Any | None) -> bool:
        """判断是否使用合并转发。"""
        cfg = _get_cfg()
        total_text_len = sum(len(s["content"]) for s in resolved if s["type"] == "text")
        return not (cfg.forward_threshold <= 0 or total_text_len <= cfg.forward_threshold)

    async def _resolve_and_filter_segments(
        self, raw_segments: list, meme_service: Any | None,
    ) -> tuple[list[dict], list[str]]:
        """将原始段解析为实际内容，过滤无效段。"""
        resolved: list[dict] = []
        meme_paths: list[str] = []

        for seg in raw_segments:
            seg_type = seg.get("type", "text")
            if seg_type == "gen_image":
                # AI 生成图片：[图片:<id>] → data/generated_images 下的文件
                img_path = get_generated_image_path(seg["content"])
                if img_path is None:
                    # 图片被清理或 ID 非法：静默跳过，不发字面标签
                    logger.debug(f"生成图片不可用，跳过: {seg['content']}")
                    continue
                abs_path = Path(img_path).absolute()
                resolved.append({
                    "type": "image",
                    "content": str(get_container_path(abs_path)),
                    "host_path": str(abs_path),
                })
                continue

            if seg_type == "tag":
                # Mermaid 图片标签：从缓存获取图片路径
                if seg["content"].startswith("mermaid:"):
                    uuid = seg["content"][8:]  # after "mermaid:"
                    img_path = get_mermaid_image_path(uuid)
                    if img_path is None:
                        # 后台渲染可能尚未落盘：短暂等待，避免把“未完成”误判为
                        # “文件不可读”并降级出无意义的占位文本。
                        from utils.text.mermaid_renderer import wait_mermaid_image
                        cfg = _get_cfg()
                        render_timeout = float(
                            getattr(cfg, "mermaid_render_timeout", 15) or 15
                        )
                        # 后台渲染最多尝试两次（单次上限 8s）且带重试间隔：
                        # 发送侧只等一个渲染超时会在“第二次尝试才成功”时
                        # 提前放弃，导致图片被静默跳过。这里放宽到两倍。
                        wait_timeout = max(render_timeout, 8.0) * 2
                        img_path = await wait_mermaid_image(uuid, timeout=wait_timeout)
                    if img_path is None:
                        # 缓存未命中 → 尝试从磁盘恢复路径
                        disk_path = _find_mermaid_cache_file(uuid)
                        if disk_path:
                            img_path = str(disk_path)
                    if img_path is None:
                        # 渲染失败/超时：静默跳过该图表，不发 [Mermaid: uuid] 文本
                        logger.debug(f"Mermaid 图片不可用，跳过: {uuid}")
                        continue
                    abs_path = Path(img_path).absolute()
                    resolved.append({
                        "type": "image",
                        "content": str(get_container_path(abs_path)),
                        "host_path": str(abs_path),
                    })
                    continue

                seg_type, seg_data = await resolve_meme_tag(seg["content"], meme_service)
                if seg_type is None:
                    continue
                assert isinstance(seg_data, dict)
                if seg_type == "image":
                    abs_path = Path(seg_data["host_path"]).absolute()
                    resolved.append({
                        "type": "image", "content": seg_data["file"],
                        "host_path": str(abs_path),
                    })
                    meme_paths.append(seg_data["original_path"])
                elif seg_type == "mface":
                    resolved.append({
                        "type": "mface",
                        "emoji_package_id": seg_data.get("emoji_package_id", ""),
                        "emoji_id": seg_data.get("emoji_id", ""),
                        "key": seg_data.get("key", ""),
                        "summary": seg_data.get("summary", ""),
                    })
                elif seg_type == "face":
                    resolved.append({"type": "face", "id": seg_data["id"]})
                elif seg_type == "text":
                    resolved.append({"type": "text", "content": seg_data["text"]})
            elif seg_type == "text":
                if seg["content"].strip():
                    resolved.append({"type": "text", "content": seg["content"]})

        return resolved, meme_paths

    async def _increment_meme_usage(self, meme_paths: list[str], meme_service: Any | None) -> None:
        """递增使用过的表情包计数。"""
        if not meme_service or not meme_paths:
            return
        try:
            for path in meme_paths:
                await meme_service.increment_usage(path)
        except Exception as e:
            logger.debug(f"递增表情包使用计数失败: {e}")

    def _log_empty_reply(self, reply: str) -> None:
        if reply.strip():
            logger.warning(f"发送消息: 回复内容解析后无有效段，原始回复: {reply[:100]}")
        else:
            logger.warning("发送消息: LLM 返回了空回复")
