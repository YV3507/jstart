# base/message.py
"""
协议无关的消息模型定义。

定义消息的入站（Incoming）和出站（Outgoing）数据模型，
使所有业务代码与具体通信协议（OneBot、微信等）解耦。

设计原则：
  - 所有消息模型使用 dataclass，简洁且可序列化
  - Incoming 系列用于接收（适配器将平台消息转换为此格式）
  - Outgoing 系列用于发送（业务代码构造后由适配器发往平台）
  - 各平台适配器负责在平台原生消息与此模型间做双向转换

关联文档：
  - 协议适配器实现：adapters/onebot_v11/message.py, adapters/wechat/message.py
  - 消息发送策略：pipeline/message_sender.py
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Union

MessageId = Union[str, int]
"""消息 ID 联合类型。不同平台消息 ID 类型不同（str/int），统一用此类型兼容。"""

UserId = Union[str, int]
"""用户 ID 联合类型。QQ 号用 int，微信等平台用 str。"""

GroupId = Union[str, int]
"""群组 ID 联合类型。QQ 群号用 int，微信等平台用 str。"""


@dataclass
class IncomingSegment:
    """入站消息段。

    表示接收到的消息中的一个片段（文本、图片、@等）。
    适配器将平台原生段对象转换为此格式。

    Attributes:
        type: 段类型（"text"、"image"、"at"、"reply"、"forward" 等）
        data: 段数据字典，不同 type 包含不同字段
    """
    type: str
    data: dict = field(default_factory=dict)

    @classmethod
    def from_data(cls, type_: str, data: dict) -> "IncomingSegment":
        """从类型和数据构造入站消息段（浅拷贝 data 防止外部修改）。"""
        return cls(type=type_, data=data.copy())


@dataclass
class IncomingMessage:
    """入站消息。

    由多个 IncomingSegment 组成，表示一条完整的接收消息。
    提供便捷方法提取纯文本、图片和 @ 目标。

    Attributes:
        segments: 消息段的有序列表
    """
    segments: list[IncomingSegment] = field(default_factory=list)

    def get_plaintext(self) -> str:
        """提取消息中所有文本段的纯文本内容，去除非文本段。"""
        texts = []
        for seg in self.segments:
            if seg.type == "text":
                texts.append(seg.data.get("text", ""))
        return "".join(texts).strip()

    def get_images(self) -> list[IncomingSegment]:
        """返回消息中所有图片段。"""
        return [seg for seg in self.segments if seg.type == "image"]

    def get_at_targets(self) -> list[str]:
        """返回消息中所有 @ 目标的用户 ID 列表。"""
        result = []
        for seg in self.segments:
            if seg.type == "at":
                val = seg.data.get("qq", "")
                if val:
                    result.append(str(val))
        return result


@dataclass
class OutgoingSegment:
    """出站消息段。

    表示要发送的消息中的一个片段。
    提供工厂类方法构造常见段类型。

    Attributes:
        type: 段类型（"text"、"image"、"at"、"mface"、"face" 等）
        data: 段数据字典
    """
    type: str
    data: dict = field(default_factory=dict)

    @classmethod
    def text(cls, text: str) -> "OutgoingSegment":
        """构造文本段。"""
        return cls(type="text", data={"text": text})

    @classmethod
    def image(cls, file: str) -> "OutgoingSegment":
        """构造图片段。

        Args:
            file: 图片路径或 URL，协议适配器会根据平台需求做进一步处理
        """
        return cls(type="image", data={"file": file})

    @classmethod
    def at(cls, user_id: str | int) -> "OutgoingSegment":
        """构造 @ 段。

        Args:
            user_id: 被 @ 的用户 ID
        """
        return cls(type="at", data={"qq": str(user_id)})

    @classmethod
    def mface(cls, emoji_package_id: str, emoji_id: str, key: str = "", summary: str = "") -> "OutgoingSegment":
        """构造商城表情段（QQ 收藏表情）。

        Args:
            emoji_package_id: 表情包 ID
            emoji_id: 表情 ID
            key: 表情 key
            summary: 表情摘要文本
        """
        return cls(type="mface", data={
            "emoji_package_id": emoji_package_id,
            "emoji_id": emoji_id,
            "key": key,
            "summary": summary,
        })

    @classmethod
    def face(cls, face_id: str) -> "OutgoingSegment":
        """构造小黄豆表情段（QQ 原生表情）。

        Args:
            face_id: 表情 ID（如 "123" 代表某小黄豆表情）
        """
        return cls(type="face", data={"id": face_id})


@dataclass
class OutgoingMessage:
    """出站消息。

    由多个 OutgoingSegment 组成，表示一条完整的待发送消息。
    提供工厂类方法构造纯文本或纯图片的简单消息。

    Attributes:
        segments: 消息段的有序列表
    """
    segments: list[OutgoingSegment] = field(default_factory=list)

    @classmethod
    def text(cls, text: str) -> "OutgoingMessage":
        """构造纯文本消息。"""
        return cls(segments=[OutgoingSegment.text(text)])

    @classmethod
    def image(cls, file: str) -> "OutgoingMessage":
        """构造纯图片消息。"""
        return cls(segments=[OutgoingSegment.image(file)])

    def is_empty(self) -> bool:
        """消息是否为空（无任何段）。"""
        return len(self.segments) == 0

    def total_text_length(self) -> int:
        """计算消息中所有文本段的总字符数（不含图片等非文本段）。"""
        return sum(
            len(s.data.get("text", ""))
            for s in self.segments
            if s.type == "text"
        )


ReplyFunc = Callable[[OutgoingMessage], Awaitable[None]]
"""异步回复函数类型。接收一个 OutgoingMessage，发送后不返回结果。"""
