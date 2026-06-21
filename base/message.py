# base/message.py
from dataclasses import dataclass, field
from typing import Optional, Callable, Awaitable, List, Union


MessageId = Union[str, int]
UserId = Union[str, int]
GroupId = Union[str, int]


@dataclass
class IncomingSegment:
    type: str
    data: dict = field(default_factory=dict)

    @classmethod
    def from_data(cls, type_: str, data: dict) -> "IncomingSegment":
        return cls(type=type_, data=data.copy())


@dataclass
class IncomingMessage:
    segments: List[IncomingSegment] = field(default_factory=list)

    def get_plaintext(self) -> str:
        texts = []
        for seg in self.segments:
            if seg.type == "text":
                texts.append(seg.data.get("text", ""))
        return "".join(texts).strip()

    def get_images(self) -> List[IncomingSegment]:
        return [seg for seg in self.segments if seg.type == "image"]

    def get_at_targets(self) -> List[str]:
        result = []
        for seg in self.segments:
            if seg.type == "at":
                val = seg.data.get("qq", "")
                if val:
                    result.append(str(val))
        return result


@dataclass
class OutgoingSegment:
    type: str
    data: dict = field(default_factory=dict)

    @classmethod
    def text(cls, text: str) -> "OutgoingSegment":
        return cls(type="text", data={"text": text})

    @classmethod
    def image(cls, file: str) -> "OutgoingSegment":
        return cls(type="image", data={"file": file})

    @classmethod
    def at(cls, user_id: Union[str, int]) -> "OutgoingSegment":
        return cls(type="at", data={"qq": str(user_id)})

    @classmethod
    def mface(cls, emoji_package_id: str, emoji_id: str, key: str = "", summary: str = "") -> "OutgoingSegment":
        return cls(type="mface", data={
            "emoji_package_id": emoji_package_id,
            "emoji_id": emoji_id,
            "key": key,
            "summary": summary,
        })

    @classmethod
    def face(cls, face_id: str) -> "OutgoingSegment":
        return cls(type="face", data={"id": face_id})


@dataclass
class OutgoingMessage:
    segments: List[OutgoingSegment] = field(default_factory=list)

    @classmethod
    def text(cls, text: str) -> "OutgoingMessage":
        return cls(segments=[OutgoingSegment.text(text)])

    @classmethod
    def image(cls, file: str) -> "OutgoingMessage":
        return cls(segments=[OutgoingSegment.image(file)])

    def is_empty(self) -> bool:
        return len(self.segments) == 0

    def total_text_length(self) -> int:
        return sum(
            len(s.data.get("text", ""))
            for s in self.segments
            if s.type == "text"
        )


ReplyFunc = Callable[[OutgoingMessage], Awaitable[None]]
