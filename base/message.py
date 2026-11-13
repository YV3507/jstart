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

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

MessageId = str | int
"""消息 ID 联合类型。不同平台消息 ID 类型不同（str/int），统一用此类型兼容。"""

UserId = str | int
"""用户 ID 联合类型。QQ 号用 int，微信等平台用 str。"""

GroupId = str | int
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

    @classmethod
    def from_cq_text(cls, text: str) -> "IncomingMessage":
        """从含 CQ 码的文本构造入站消息。

        文本中形如 ``[CQ:at,qq=123]`` / ``[CQ:face,id=14]`` /
        ``[CQ:reply,id=456]`` / ``[CQ:poke,qq=123]`` 的片段会解析为
        对应的消息段，其余文本保留为 text 段。
        """
        return cls(segments=parse_cq_codes(text))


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


# ── CQ 码（协议无关解析层）─────────────────────────────────────
#
# 业务层（命令、工具、LLM 输出）可能产生 CQ 码形式的文本：
#   [CQ:at,qq=123]、[CQ:face,id=14]、[CQ:reply,id=456]、[CQ:poke,qq=123]
# 各适配器发送前用本模块解析，再通过自己的「CQ 码 → 平台原生」字典
# 转换成平台能理解的消息段；平台没有对应能力时解析函数返回 None，
# 该片段被丢弃，不影响其他适配器的原有行为。

CQ_CODE_RE = re.compile(
    r"\[CQ:(?P<type>[A-Za-z0-9_.\-]+)(?P<params>(?:,[^\]]*)?)\]"
)

CQ_SUPPORTED_TYPES = frozenset({"at", "face", "reply", "poke"})
"""协议无关层内置支持的 CQ 码类型；未列出的 CQ 码按普通文本保留。"""

_CQ_UNESCAPE = (
    ("&#91;", "["),
    ("&#93;", "]"),
    ("&#44;", ","),
    # &amp; 必须最后还原，否则会把 &amp;#91; 之类的组合误还原成 [
    ("&amp;", "&"),
)
_CQ_ESCAPE = (("&", "&amp;"), ("[", "&#91;"), ("]", "&#93;"), (",", "&#44;"))


def _unescape_cq_value(value: str) -> str:
    for escaped, raw in _CQ_UNESCAPE:
        value = value.replace(escaped, raw)
    return value


def escape_cq_value(value: str) -> str:
    """转义放进 CQ 码参数里的值（& [ ] , 四个字符）。"""
    for raw, escaped in _CQ_ESCAPE:
        value = value.replace(raw, escaped)
    return value


def parse_cq_params(params: str) -> dict[str, str]:
    """把 CQ 码参数串（``,key=value,key2=value2``）解析为字典（值反转义）。"""
    data: dict[str, str] = {}
    for part in (params or "").lstrip(",").split(","):
        if not part:
            continue
        key, sep, val = part.partition("=")
        if not sep:
            continue
        data[key.strip()] = _unescape_cq_value(val)
    return data


def parse_cq_codes(text: str) -> list[IncomingSegment]:
    """把含 CQ 码的文本解析为消息段列表。

    - 支持 ``at/face/reply/poke``（见 :data:`CQ_SUPPORTED_TYPES`）；
    - 其他 CQ 码（如 image/record）无法在协议无关层统一表达，
      原样保留为文本，避免内容丢失；
    - 普通文本按位置保留为 text 段。
    """
    if not text:
        return []
    segments: list[IncomingSegment] = []
    last = 0
    for match in CQ_CODE_RE.finditer(text):
        cq_type = match.group("type").lower()
        if cq_type not in CQ_SUPPORTED_TYPES:
            continue
        if match.start() > last:
            segments.append(IncomingSegment("text", {"text": text[last:match.start()]}))
        segments.append(IncomingSegment(cq_type, parse_cq_params(match.group("params"))))
        last = match.end()
    if last < len(text):
        segments.append(IncomingSegment("text", {"text": text[last:]}))
    return segments


def format_cq_code(cq_type: str, data: dict) -> str:
    """把段数据格式化为 CQ 码文本（主要用于测试与调试）。"""
    params = "".join(
        f",{key}={escape_cq_value(str(value))}"
        for key, value in data.items()
        if value is not None and value != ""
    )
    return f"[CQ:{cq_type}{params}]"


def segment_to_cq_text(seg: IncomingSegment) -> str:
    """把入站段转成 CQ 码文本；不支持的段返回空串。"""
    if seg.type == "text":
        return str(seg.data.get("text") or "")
    if seg.type in CQ_SUPPORTED_TYPES:
        return format_cq_code(seg.type, seg.data)
    return ""


def get_cq_native_parsers(adapter: object) -> dict[str, Callable[[dict], object]]:
    """取适配器声明的「CQ 码 → 平台原生」解析字典。

    适配器可用类属性 ``cq_native_parsers`` 声明，例如 OneBot 把
    ``at`` 映射为 :class:`OutgoingSegment`；没有该属性的适配器返回
    空字典（所有 CQ 码按普通文本保留）。
    """
    parsers = getattr(adapter, "cq_native_parsers", None)
    return parsers if isinstance(parsers, dict) else {}


def expand_cq_segments(
    segments: list[OutgoingSegment],
    parsers: dict[str, Callable[[dict], object]],
) -> list[OutgoingSegment]:
    """按适配器解析字典展开出站消息文本中的 CQ 码。

    - 文本段里的 CQ 码逐个交给 ``parsers[type]``；
    - 解析函数返回 :class:`OutgoingSegment` 则替换为对应段，
      返回 ``str`` 则替换为文本段；
    - 返回 ``None`` / ``False``（平台无对应能力）时丢弃该片段；
    - 字典里没有的类型原样保留为文本。
    """
    expanded: list[OutgoingSegment] = []
    for seg in segments:
        if seg.type != "text":
            expanded.append(seg)
            continue
        text = str(seg.data.get("text") or "")
        last = 0
        for match in CQ_CODE_RE.finditer(text):
            cq_type = match.group("type").lower()
            parser = parsers.get(cq_type)
            if parser is None:
                continue
            if match.start() > last:
                expanded.append(OutgoingSegment.text(text[last:match.start()]))
            result = parser(parse_cq_params(match.group("params")))
            if isinstance(result, OutgoingSegment):
                expanded.append(result)
            elif isinstance(result, str):
                expanded.append(OutgoingSegment.text(result))
            last = match.end()
        if last < len(text):
            expanded.append(OutgoingSegment.text(text[last:]))
    return expanded
