# adapters/onebot_v11/napcat_compat.py
"""
NapCat OneBot V11 实现差异隔离层。

职责：
  将 NapCat 与标准 OneBot V11 协议之间的行为差异集中在此模块，
  使 adapters/onebot_v11/message.py 的主转换逻辑保持纯净，
  不受特定实现兼容代码的侵入。

隔离范围（当前）：
  - share/location：NapCat 不支持发送，NapCat 模式下自动转为文本描述
  - markdown：NapCat 仅在合并转发节点内支持发送，直接发送时转为文本描述
  - 合并转发节点：NapCat protobuf 要求 user_id 为数字类型，自动做 str→int 转换

设计原则：
  - 模块无状态：所有函数为纯函数或依赖全局配置
  - 返回 None = "无需特殊处理"，调用方按标准逻辑执行
  - 模块外不应直接调用 _is_napcat_mode()，统一通过 apply_* 入口

关联文档：
  - NapCat 消息格式 V4：https://doc.napneko.icu/develop/msg
  - OneBot V11 适配器：adapters/onebot_v11/message.py
  - 适配器配置：base/config_views/system_configs.py (OneBotConfig)
"""


from base.message import IncomingSegment, OutgoingSegment
from utils.infra.logger import logger


def _is_napcat_mode() -> bool:
    """检查适配器是否配置为 NapCat 模式。

    Returns:
        True 表示当前为 NapCat 模式，False 为标准模式或配置读取失败。
    """
    try:
        from core.config_view import OneBotConfig
        cfg = OneBotConfig.from_global()
        return cfg.one_bot_adapter_mode == "napcat"
    except Exception:
        return False


def apply_napcat_segment_fallback(seg: OutgoingSegment) -> OutgoingSegment | None:
    """NapCat 模式下处理不受支持的出站段类型。

    对于 NapCat 明确不支持发送的段类型，返回文本替换段；
    对于 NapCat 有限支持的段类型，仅记录警告；
    非 NapCat 模式或不受影响的段类型，返回 None。

    Args:
        seg: 待发送的出站消息段。

    Returns:
        替换后的文本段（需替换时），或 None（无需替换/非 NapCat 模式）。
        调用方应检查返回值，非 None 时使用替换段替代原段。
    """
    if not _is_napcat_mode():
        return None

    seg_type = seg.type
    data = seg.data

    if seg_type == "share":
        title = data.get("title", "")
        url = data.get("url", "")
        text = f"[链接分享] {title}: {url}" if title else f"[链接分享] {url}"
        logger.warning(
            "NapCat 不支持发送 share 段，已转为文本描述 (title=%s)", title
        )
        return OutgoingSegment(type="text", data={"text": text})

    if seg_type == "location":
        title = data.get("title", "")
        lat = data.get("lat", "0")
        lon = data.get("lon", "0")
        text = f"[位置] {title} ({lat}, {lon})" if title else f"[位置] ({lat}, {lon})"
        logger.warning(
            "NapCat 不支持发送 location 段，已转为文本描述 (title=%s)", title
        )
        return OutgoingSegment(type="text", data={"text": text})

    if seg_type == "markdown":
        content = data.get("data") or data.get("content", "")
        preview = content[:80] + "..." if len(content) > 80 else content
        text = f"[Markdown 消息] {preview}"
        logger.warning(
            "NapCat 仅在合并转发节点内支持 markdown 段，当前场景无法直接发送，已转为文本描述"
        )
        return OutgoingSegment(type="text", data={"text": text})

    if seg_type == "shake":
        logger.warning("NapCat 不支持发送 shake 段，已转为文本描述")
        return OutgoingSegment(type="text", data={"text": "[窗口抖动]"})

    if seg_type == "lightapp":
        title = data.get("title", "") or data.get("text", "")
        text = f"[小程序卡片] {title}" if title else "[小程序卡片]"
        logger.warning(
            "NapCat 不支持直接发送 lightapp 段，需通过 get_mini_app_ark 接口发送，已转为文本描述"
        )
        return OutgoingSegment(type="text", data={"text": text})

    return None


def apply_napcat_inbound_image(seg: IncomingSegment) -> IncomingSegment:
    """NapCat 模式下增强入站 image 段的元数据标注。

    NapCat 以 image(file=marketface) 形式上报商城表情，此函数自动
    在 data 中补入 sub_type="marketface" 标记，方便下游区分处理。
    非 NapCat 模式或非 image 段的输入原样返回。

    Args:
        seg: 入站消息段（就地修改其 data，并返回同一实例）

    Returns:
        增强后的 IncomingSegment，调用方可直接使用。
    """
    if not _is_napcat_mode():
        return seg

    if seg.type == "image" and seg.data.get("file") == "marketface":
        seg.data["sub_type"] = "marketface"

    return seg


def apply_napcat_forward_nodes(nodes: list[dict]) -> list[dict]:
    """NapCat 模式下修正合并转发节点的字段类型。

    NapCat 底层使用 protobuf 协议通信，要求合并转发节点中的 user_id
    字段为数字类型（int），而非标准 OneBot V11 的字符串类型。
    此函数将 user_id 从 str 转为 int，避免 NapCat 报 "Get Uid Error"。

    Args:
        nodes: forward_nodes_to_onebot() 产出的节点字典列表。

    Returns:
        修正后的节点列表（NapCat 模式），或原样返回（非 NapCat 模式）。
    """
    if not _is_napcat_mode():
        return nodes

    for node in nodes:
        data = node.get("data", {})
        if "user_id" in data:
            try:
                data["user_id"] = int(data["user_id"])
            except (ValueError, TypeError):
                data["user_id"] = 0

    return nodes
