# pipeline/message_sender.py
"""
消息发送模块

职责：
  将 LLM 生成的回复文本发送到目标平台。
  通过策略模式 + 模板方法将协议相关的发送逻辑与通用编排逻辑分离。

设计：
  - _BaseSendStrategy：模板方法基类（通用编排逻辑）
  - _ProtocolSendStrategy：协议前置模式的发送实现（使用 BotProtocol）
  - _OneBotSendStrategy：传统 OneBot 模式的发送实现（使用 Bot + send_func）
  - MessageSender：通用编排器（段解析、转发决策、meme 计数）

重构说明（2026-06）：
  原 _ProtocolSendStrategy 和 _OneBotSendStrategy 存在大量重复代码。
  通过模板方法模式将迭代、分块、退避等公共编排逻辑上移到 _BaseSendStrategy，
  各子类仅需实现平台相关的 _do_send_segment 和 _do_send_forward。
  代码量减少约 40%。
"""

import random
from pathlib import Path
from typing import Optional, Callable, Awaitable, TYPE_CHECKING, Union, Any, List, Tuple
import asyncio
from abc import ABC, abstractmethod

from core.config_view import ContextConfig
from utils.infra.logger import logger
from utils.text.text_utils import log_sent_message
from utils.text.meme_utils import split_meme_segments, resolve_meme_tag, get_container_path
from utils.text.mermaid_renderer import get_mermaid_image_path, _MERMAID_TAG_RE

if TYPE_CHECKING:
    from nonebot.adapters.onebot.v11 import Bot, MessageEvent, Message, MessageSegment
    from nonebot.adapters.onebot.v11.exception import ActionFailed
    from base.bot_protocol import BotProtocol
    from base.message import OutgoingMessage


def _get_cfg() -> ContextConfig:
    return ContextConfig.from_global()


SendFunc = Callable[..., Awaitable[None]]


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


def _chunk_text(text: str, max_length: int) -> List[str]:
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
    async def _do_send_segment(self, seg: dict, is_first: bool, send_func: Optional[SendFunc] = None) -> None:
        """
        发送一个解析后的段。

        子类需处理 text / image / mface / face 四种类型，
        并按平台 API 构造对应的消息对象发送。
        错误处理（含重试）由子类自行决定。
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

    # ── 分段发送模板方法 ──────────────────────────────────────

    async def send_segments(
        self, resolved: list, send_func: Optional[SendFunc], is_parallel: bool,
        original_reply: str = "",
    ) -> None:
        """
        将解析后的段逐条发送（含段间退避）。

        模板方法：
          1. 合并连续文本段
          2. 遍历段，段间随机休眠 0.5~3s
          3. 委托 _do_send_segment 发送每个段
        """
        if not resolved:
            logger.warning("send_segments: 解析后无有效段，无内容可发送")
            return
        merged = _merge_consecutive_text_segments(resolved)
        for idx, seg in enumerate(merged):
            if idx > 0:
                await asyncio.sleep(random.uniform(0.5, 3.0))
            is_first = (idx == 0 and is_parallel)
            try:
                await self._do_send_segment(seg, is_first, send_func)
            except Exception:
                logger.exception(f"发送段失败 (type={seg.get('type')})")

    # ── 合并转发模板方法 ──────────────────────────────────────

    async def send_as_forward(
        self, resolved: list, send_func: Optional[SendFunc], is_parallel: bool,
    ) -> None:
        """
        尝试合并转发，失败时降级为分段发送。

        模板方法：
          1. 委托 _do_send_forward 尝试合并转发
          2. 返回 False 或抛异常时降级为分段发送
        """
        try:
            success = await self._do_send_forward(resolved, is_parallel)
            if not success:
                await self.send_segments(resolved, send_func, is_parallel)
        except Exception:
            logger.warning("合并转发失败，降级为分段发送")
            await self.send_segments(resolved, send_func, is_parallel)


# ════════════════════════════════════════════════════════════
# 协议前置模式实现（BotProtocol）
# ════════════════════════════════════════════════════════════

class _ProtocolSendStrategy(_BaseSendStrategy):
    """协议前置模式的发送实现。"""

    def __init__(
        self, bot_adapter: "BotProtocol", is_group: bool,
        group_id: Optional[int], user_id: int, message_id: int,
        bot_nickname: str,
    ):
        self._bot_adapter = bot_adapter
        self._is_group_val = is_group
        self._group_id = group_id
        self._user_id_val = user_id
        self._message_id_val = message_id
        self._bot_nickname_val = bot_nickname

    @property
    def self_id(self) -> str:
        return self._bot_adapter.self_id

    @property
    def _is_group(self) -> bool:
        return self._is_group_val

    @property
    def _user_id(self) -> int:
        return self._user_id_val

    @property
    def _message_id(self) -> int:
        return self._message_id_val

    @property
    def _bot_nickname(self) -> str:
        return self._bot_nickname_val

    @property
    def _target(self) -> str:
        return str(self._group_id) if self._is_group else str(self._user_id)

    async def _do_send_segment(self, seg: dict, is_first: bool, send_func: Optional[SendFunc] = None) -> None:
        from base.message import OutgoingMessage, OutgoingSegment

        seg_type = seg["type"]
        try:
            if seg_type == "text":
                segments = []
                if is_first:
                    segments.append(OutgoingSegment.at(str(self._user_id)))
                    segments.append(OutgoingSegment.text(" "))
                segments.append(OutgoingSegment.text(seg["content"]))
                await self._bot_adapter.send_message(
                    self._target, OutgoingMessage(segments=segments),
                    is_group=self._is_group,
                    reply_to=self._message_id if is_first else None,
                )
            elif seg_type == "image":
                await self._bot_adapter.send_message(
                    self._target, OutgoingMessage.image(seg["content"]),
                    is_group=self._is_group,
                    reply_to=self._message_id if is_first else None,
                )
            elif seg_type == "mface":
                await self._bot_adapter.send_message(
                    self._target, OutgoingMessage(segments=[OutgoingSegment.mface(
                        emoji_package_id=seg.get("emoji_package_id", ""),
                        emoji_id=seg.get("emoji_id", ""),
                        key=seg.get("key", ""),
                        summary=seg.get("summary", ""),
                    )]),
                    is_group=self._is_group,
                    reply_to=self._message_id if is_first else None,
                )
            elif seg_type == "face":
                await self._bot_adapter.send_message(
                    self._target, OutgoingMessage(segments=[OutgoingSegment.face(seg["id"])]),
                    is_group=self._is_group,
                    reply_to=self._message_id if is_first else None,
                )
        except Exception:
            logger.exception("协议模式分段发送失败")

    async def _do_send_forward(self, resolved: list, is_parallel: bool) -> bool:
        from base.bot_protocol import ForwardNode
        from base.message import OutgoingMessage, OutgoingSegment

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
                        if is_parallel and not first_text_done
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

        await self._bot_adapter.send_forward(
            self._target, forward_nodes, is_group=self._is_group,
        )
        return True


# ════════════════════════════════════════════════════════════
# 传统 OneBot 模式实现（nonebot Bot + send_func）
# ════════════════════════════════════════════════════════════

class _OneBotSendStrategy(_BaseSendStrategy):
    """传统 OneBot 模式的发送实现。"""

    def __init__(
        self, bot, event, is_group: bool,
        group_id: Optional[int], user_id: int, message_id: int,
        bot_nickname: str,
    ):
        self._bot = bot
        self._event = event
        self._is_group_val = is_group
        self._group_id = group_id
        self._user_id_val = user_id
        self._message_id_val = message_id
        self._bot_nickname_val = bot_nickname

    @property
    def self_id(self) -> str:
        return str(self._bot.self_id)

    @property
    def _is_group(self) -> bool:
        return self._is_group_val

    @property
    def _user_id(self) -> int:
        return self._user_id_val

    @property
    def _message_id(self) -> int:
        return self._message_id_val

    @property
    def _bot_nickname(self) -> str:
        return self._bot_nickname_val

    async def _do_send_segment(self, seg: dict, is_first: bool, send_func: Optional[SendFunc] = None) -> None:
        from nonebot.adapters.onebot.v11 import Message, MessageSegment
        from nonebot.adapters.onebot.v11.exception import ActionFailed

        assert send_func is not None, "send_func is required in OneBot mode"

        seg_type = seg["type"]
        for attempt in range(3):
            try:
                if seg_type == "text":
                    if is_first:
                        msg = Message(
                            MessageSegment.reply(self._message_id)
                            + MessageSegment.text(seg["content"])
                        )
                    else:
                        msg = Message(seg["content"])
                    await send_func(msg)
                elif seg_type == "image":
                    img_path = Path(seg.get("host_path", seg["content"]))
                    try:
                        img_uri = Path(seg["content"]).as_uri()
                        if is_first:
                            msg = Message(
                                MessageSegment.reply(self._message_id)
                                + MessageSegment.image(file=img_uri)
                            )
                        else:
                            msg = Message(MessageSegment.image(file=img_uri))
                        await asyncio.wait_for(send_func(msg), timeout=30)
                        logger.debug(f"分段发送图片成功: {img_path}")
                    except asyncio.TimeoutError:
                        logger.warning(
                            f"分段发送图片超时（路径={img_path}），跳过该段"
                        )
                        break
                    except Exception as exc:
                        logger.warning(
                            f"分段发送图片失败（路径={img_path}），跳过该段: {exc}"
                        )
                        break
                elif seg_type == "mface":
                    mface = MessageSegment("mface", {
                        "emoji_package_id": seg.get("emoji_package_id", ""),
                        "emoji_id": seg.get("emoji_id", ""),
                        "key": seg.get("key", ""),
                        "summary": seg.get("summary", ""),
                    })
                    if is_first:
                        msg = Message(MessageSegment.reply(self._message_id)) + mface
                    else:
                        msg = Message() + mface
                    await send_func(msg)
                elif seg_type == "face":
                    face = MessageSegment.face(int(seg["id"]))
                    if is_first:
                        msg = Message(MessageSegment.reply(self._message_id)) + face
                    else:
                        msg = Message() + face
                    await send_func(msg)
                break
            except ActionFailed as af:
                if "每分钟" in str(af):
                    wait = (attempt + 1) * 6
                    logger.warning(
                        f"分段发送触发限速，{wait}s 后重试 ({attempt + 1}/3)"
                    )
                    await asyncio.sleep(wait)
                else:
                    logger.warning(
                        f"分段发送失败（段类型={seg_type}），跳过该段: {af}"
                    )
                    break
            except Exception as exc:
                logger.warning(f"分段发送异常（段类型={seg_type}），跳过该段: {exc}")
                break

    async def send_segments(
        self, resolved: list, send_func: Optional[SendFunc], is_parallel: bool,
        original_reply: str = "",
    ) -> None:
        """覆写基类：保留 OneBot 特有的日志记录。"""
        await super().send_segments(resolved, send_func, is_parallel, original_reply)
        log_sent_message(self._event, original_reply, is_forward=False)

    async def _do_send_forward(self, resolved: list, is_parallel: bool) -> bool:
        from nonebot.adapters.onebot.v11 import Message, MessageSegment

        cfg = _get_cfg()
        MAX_LENGTH = cfg.max_message_length
        MAX_FORWARD_NODES = 50

        forward_nodes = []
        first_text_done = False

        for seg in resolved:
            seg_type = seg["type"]
            if seg_type == "text":
                for chunk in _chunk_text(seg["content"], MAX_LENGTH):
                    if is_parallel and not first_text_done:
                        content = Message(
                            MessageSegment.at(self._user_id)
                            + MessageSegment.text(" ")
                            + MessageSegment.text(chunk)
                        )
                        first_text_done = True
                    else:
                        content = MessageSegment.text(chunk)
                    forward_nodes.append({
                        "type": "node",
                        "data": {
                            "name": self._bot_nickname,
                            "uin": self._bot.self_id,
                            "content": content,
                        },
                    })
            elif seg_type == "image":
                img_path = Path(seg.get("host_path", seg["content"]))
                try:
                    if not img_path.exists():
                        raise FileNotFoundError(str(img_path))
                    # 使用 file:// URI 而非 base64://，避免 OneBot 实现（如 NapCat）
                    # 在合并转发节点中对 base64 图片渲染失败的问题
                    img_uri = Path(seg["content"]).as_uri()
                    forward_nodes.append({
                        "type": "node",
                        "data": {
                            "name": self._bot_nickname,
                            "uin": self._bot.self_id,
                            "content": MessageSegment.image(file=img_uri),
                        },
                    })
                except Exception as img_err:
                    logger.warning(
                        f"合并转发嵌入图片失败: {img_err}，降级为分段发送以保持顺序"
                    )
                    return False
            elif seg_type == "mface":
                forward_nodes.append({
                    "type": "node",
                    "data": {
                        "name": self._bot_nickname,
                        "uin": self._bot.self_id,
                        "content": MessageSegment("mface", {
                            "emoji_package_id": seg.get("emoji_package_id", ""),
                            "emoji_id": seg.get("emoji_id", ""),
                            "key": seg.get("key", ""),
                            "summary": seg.get("summary", ""),
                        }),
                    },
                })
            elif seg_type == "face":
                forward_nodes.append({
                    "type": "node",
                    "data": {
                        "name": self._bot_nickname,
                        "uin": self._bot.self_id,
                        "content": MessageSegment.face(int(seg["id"])),
                    },
                })

        if not forward_nodes:
            return False

        if len(forward_nodes) > MAX_FORWARD_NODES:
            logger.warning(
                f"合并转发节点数 ({len(forward_nodes)}) 超限 ({MAX_FORWARD_NODES})，降级为分段发送"
            )
            return False

        kwargs = {"group_id": self._group_id} if self._is_group else {"user_id": self._user_id}
        await self._bot.send_forward_msg(**kwargs, messages=forward_nodes)
        logger.debug(f"已发送合并转发消息，共 {len(forward_nodes)} 条")
        log_sent_message(self._event, is_forward=True, segment_count=len(forward_nodes))
        return True


# ════════════════════════════════════════════════════════════
# Mermaid 缓存文件磁盘恢复
# ════════════════════════════════════════════════════════════

_MERMAID_CACHE_DIR: Optional[Path] = None


def _get_mermaid_cache_dir() -> Path:
    """获取 mermaid 缓存目录的绝对路径。"""
    global _MERMAID_CACHE_DIR
    if _MERMAID_CACHE_DIR is None:
        from utils.text.mermaid_renderer import _resolve_cache_dir
        _MERMAID_CACHE_DIR = _resolve_cache_dir()
    return _MERMAID_CACHE_DIR


def _find_mermaid_cache_file(uuid: str) -> Optional[Path]:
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

class MessageSender:
    """
    消息发送编排器。

    职责：
      - 解析回复文本中的表情标签
      - 决定使用合并转发还是分段发送
      - 交由策略类执行协议相关的发送逻辑
    """

    def __init__(
        self, bot=None, event=None,
        is_group: bool = False, group_id: Optional[int] = None, user_id: int = 0,
        message_id: int = 0, bot_nickname: str = "",
        bot_adapter: Optional["BotProtocol"] = None,
    ):
        self._strategy: _BaseSendStrategy
        if bot_adapter is not None:
            self._strategy = _ProtocolSendStrategy(
                bot_adapter=bot_adapter, is_group=is_group,
                group_id=group_id, user_id=user_id,
                message_id=message_id, bot_nickname=bot_nickname,
            )
        else:
            assert bot is not None and event is not None
            self._strategy = _OneBotSendStrategy(
                bot=bot, event=event, is_group=is_group,
                group_id=group_id, user_id=user_id,
                message_id=message_id, bot_nickname=bot_nickname,
            )

    @classmethod
    def from_base(
        cls, target_id: str, is_group: bool, nickname: str,
        bot_adapter: "BotProtocol", message_id: Optional[int] = None,
    ) -> "MessageSender":
        """从协议前置模式参数构造 MessageSender。"""
        return cls(
            bot_adapter=bot_adapter,
            is_group=is_group,
            group_id=int(target_id) if is_group and target_id.isdigit() else None,
            user_id=int(target_id) if not is_group and target_id.isdigit() else 0,
            message_id=message_id or 0,
            bot_nickname=nickname,
        )

    async def send_reply(
        self,
        reply: str,
        send_func: Optional[SendFunc] = None,
        current_active: int = 1,
        meme_service: Optional[Any] = None,
    ) -> None:
        """
        发送 LLM 回复。

        步骤：
          0. 将 [mermaid:UUID] 占位符转换为 [表情:mermaid:UUID] 标签
          1. 按表情标签切分回复文本
          2. 解析每个标签为实际内容（图片/表情/文本）
          3. 根据文本长度决定合并转发或分段发送
          4. 递增使用过的表情包计数
        """
        # Step 0: 将 [mermaid:UUID] 转为 [表情:mermaid:UUID] 供下游切分
        reply = _MERMAID_TAG_RE.sub(r'[表情:mermaid:\1]', reply)

        # 始终按 [表情:XX] 标签切分，使 mermaid 图片标签能被下游识别
        raw_segments = split_meme_segments(reply)
        resolved, meme_paths = await self._resolve_and_filter_segments(raw_segments, meme_service)

        if self._should_use_forward(resolved, meme_service):
            await self._strategy.send_as_forward(resolved, send_func, current_active > 1)
        else:
            await self._strategy.send_segments(resolved, send_func, current_active > 1, reply)

        await self._increment_meme_usage(meme_paths, meme_service)

    def _should_use_forward(self, resolved: list, meme_service: Optional[Any]) -> bool:
        """判断是否使用合并转发。"""
        cfg = _get_cfg()
        total_text_len = sum(len(s["content"]) for s in resolved if s["type"] == "text")
        if cfg.forward_threshold <= 0 or total_text_len <= cfg.forward_threshold:
            return False
        return True

    async def _resolve_and_filter_segments(
        self, raw_segments: list, meme_service: Optional[Any],
    ) -> Tuple[List[dict], List[str]]:
        """将原始段解析为实际内容，过滤无效段。"""
        resolved: List[dict] = []
        meme_paths: List[str] = []

        for seg in raw_segments:
            seg_type = seg.get("type", "text")
            if seg_type == "tag":
                # Mermaid 图片标签：从缓存获取图片路径
                if seg["content"].startswith("mermaid:"):
                    uuid = seg["content"][8:]  # after "mermaid:"
                    img_path = get_mermaid_image_path(uuid)
                    if img_path:
                        abs_path = Path(img_path).absolute()
                        resolved.append({
                            "type": "image",
                            "content": str(get_container_path(abs_path)),
                            "host_path": str(abs_path),
                        })
                    else:
                        # 缓存未命中 → 尝试从磁盘恢复路径
                        disk_path = _find_mermaid_cache_file(uuid)
                        if disk_path:
                            resolved.append({
                                "type": "image",
                                "content": str(get_container_path(disk_path)),
                                "host_path": str(disk_path),
                            })
                            logger.debug(f"Mermaid 磁盘恢复: {uuid}")
                        else:
                            # 完全找不到图片 → 降级为文本，至少用户能看到
                            logger.warning(f"Mermaid 缓存未命中: {uuid}，降级为文本")
                            resolved.append({
                                "type": "text",
                                "content": f"\n[Mermaid: {uuid}]\n",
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

    async def _increment_meme_usage(self, meme_paths: List[str], meme_service: Optional[Any]) -> None:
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
