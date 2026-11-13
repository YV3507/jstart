# core/event_bindings.py
"""
NoneBot 事件绑定层 — 项目中唯一直接导入 nonebot 的地方。

职责：
  1. 将所有 handler 函数注册到 dispatcher（仅元数据，无副作用）
  2. 提供 bind_all() 函数，在 bot.py 启动时创建 NoneBot matchers 并绑定 handler

此文件的 module-level 代码（dispatcher.register_xxx）仅操作纯数据，
不产生任何 NoneBot 副作用，可在测试环境中安全导入。
"""

import contextlib
from collections.abc import Awaitable
from typing import Any

from nonebot import on_command, on_message, on_notice
from nonebot.adapters.onebot.v11 import Bot as OneBotBot
from nonebot.adapters.onebot.v11 import MessageEvent as OneBotMsgEvent
from nonebot.adapters.onebot.v11 import NoticeEvent as OneBotNoticeEvent
from nonebot.adapters.onebot.v11 import PokeNotifyEvent
from nonebot.exception import FinishedException

from adapters.onebot_v11.bot import OneBotBotAdapter
from adapters.onebot_v11.event import (
    message_event_from_onebot,
    notice_event_from_onebot,
)
from adapters.onebot_v11.message import outgoing_to_onebot
from base.bot_protocol import (
    CAP_EMOJI_REACTION,
    CAP_GROUP_SIGN,
    CAP_ONLINE_STATUS,
    CAP_SEND_POKE,
)
from base.message import OutgoingMessage
from commands.actions import handle_poke

# ══════════════════════════════════════════════════════════════════
# 导入 handler 函数（纯函数模块，无 nonebot 副作用）
# ══════════════════════════════════════════════════════════════════
# commands
from commands.meme_admin import (
    handle_add_meme,
    handle_delete_meme,
    handle_list_memes,
    handle_update_tags,
    handle_view_tags,
)
from commands.meme_user import handle_send_meme

# commands — NapCat 管理员
from commands.napcat_admin import (
    handle_emoji_like,
    handle_group_sign,
    handle_set_online_status,
)
from commands.others_admin import (
    handle_hot_reload,
    handle_reload_config,
    handle_test,
)
from core.dispatcher import dispatcher
from core.services.kick_storm import record_kick as _record_kick

# handlers
from handlers.collector import handle_collect_meme
from handlers.poke import handle_poke_notice
from utils.infra.logger import logger

# ══════════════════════════════════════════════════════════════════
# 注册到 dispatcher（零副作用）
# ══════════════════════════════════════════════════════════════════

# ── 管理员命令（meme_admin） ──
dispatcher.register_command("查看标签", handle_view_tags,
                            aliases={"查看表情包标签"}, priority=10, block=True)
dispatcher.register_command("修改标签", handle_update_tags,
                            aliases={"更新标签"}, priority=10, block=True)
dispatcher.register_command("添加表情包", handle_add_meme,
                            aliases={"上传表情包"}, priority=10, block=True)
dispatcher.register_command("列出表情", handle_list_memes,
                            aliases={"表情列表"}, priority=10, block=True)
dispatcher.register_command("删除表情", handle_delete_meme,
                            aliases={"删除表情包"}, priority=10, block=True)

# ── 用户命令（meme_user） ──
dispatcher.register_command("发", handle_send_meme,
                            aliases={"发送", "表情", "随机表情", "发个表情", "说"},
                            priority=10, block=True)

# ── 用户动作命令（actions） ──
dispatcher.register_command(
    "戳", handle_poke, priority=10, block=True,
    required_capabilities={CAP_SEND_POKE},
)

# ── 管理员系统命令（others_admin） ──
dispatcher.register_command("测试", handle_test, priority=5, block=True)
dispatcher.register_command("重启", handle_hot_reload,
                            aliases={"重启机器人"}, priority=5, block=True)
dispatcher.register_command("重载服务", handle_reload_config,
                            aliases={"热重载"}, priority=5, block=True)

# ── 管理员 NapCat 命令 ──
dispatcher.register_command(
    "贴表情", handle_emoji_like,
    aliases={"表情回应", "表情回复"}, priority=10, block=True,
    required_capabilities={CAP_EMOJI_REACTION},
)
dispatcher.register_command(
    "签到", handle_group_sign,
    aliases={"群签到"}, priority=10, block=True,
    required_capabilities={CAP_GROUP_SIGN},
)
dispatcher.register_command(
    "在线状态", handle_set_online_status,
    aliases={"状态设置", "在线"}, priority=10, block=True,
    required_capabilities={CAP_ONLINE_STATUS},
)

# ── 消息处理器 ──
dispatcher.register_message_handler(handle_collect_meme, priority=99, block=False)

# ── 通知处理器 ──
dispatcher.register_notice_handler(handle_poke_notice, notice_type="poke")


# ══════════════════════════════════════════════════════════════════
# bind_all() — 绑定到 NoneBot（需在 nonebot.init() 之后调用）
# ══════════════════════════════════════════════════════════════════


def _make_send_func(matcher: Any) -> Any:
    """为 NoneBot matcher 创建 send_func / finish_func。"""

    async def send_func(message):
        if isinstance(message, OutgoingMessage):
            onebot_msg = outgoing_to_onebot(message)
            # 只有一个段时，直接发送段让 OneBot 处理更自然
            await matcher.send(onebot_msg)
        else:
            await matcher.send(message)

    async def finish_func(message=""):
        if isinstance(message, OutgoingMessage):
            onebot_msg = outgoing_to_onebot(message)
            await matcher.finish(onebot_msg)
        elif message:
            await matcher.finish(message)
        else:
            await matcher.finish()

    return send_func, finish_func


async def _safe_dispatch(matcher: Any, tag: str, coro: Awaitable[Any]) -> None:
    """执行 handler 协程：FinishedException 透传，其余异常记录日志并向用户提示。

    原因：handler 抛异常时 NoneBot 仅写日志，用户无任何反馈（命令静默失败）。
    捕获后发送提示，避免用户误以为命令未生效；finish() 的 FinishedException
    是 NoneBot 正常结束信号，必须透传。
    """
    try:
        await coro
    except FinishedException:
        raise
    except Exception as e:
        logger.error(f"{tag} 处理异常: {type(e).__name__}: {e}", exc_info=True)
        with contextlib.suppress(Exception):
            await matcher.send("操作失败，请稍后重试")


def _bind_command(name: str, defn: Any) -> None:
    """将单个命令绑定到 NoneBot on_command。"""
    aliases = set(defn.aliases) if defn.aliases else set()
    cmd = on_command(name, aliases=aliases, priority=defn.priority, block=defn.block)

    send_func, finish_func = _make_send_func(cmd)

    @cmd.handle()
    async def _wrapped(bot: OneBotBot, event: OneBotMsgEvent):
        base_event = message_event_from_onebot(event, str(bot.self_id))
        adapter = OneBotBotAdapter(bot)
        await _safe_dispatch(cmd, f"命令 {name!r}", defn.handler(base_event, adapter, send_func, finish_func))


def _bind_message_handler(defn: Any) -> None:
    """将单个消息处理器绑定到 NoneBot on_message。"""
    matcher = on_message(priority=defn.priority, block=defn.block)
    send_func, finish_func = _make_send_func(matcher)

    @matcher.handle()
    async def _wrapped(bot: OneBotBot, event: OneBotMsgEvent):
        base_event = message_event_from_onebot(event, str(bot.self_id))
        adapter = OneBotBotAdapter(bot)
        await _safe_dispatch(matcher, "消息处理器", defn.handler(base_event, adapter, send_func, finish_func))


def _track_kick_if_decrease(event: Any) -> None:
    """对群踢人（group_decrease.kick）通知做风暴计数，其余通知忽略。

    OneBot 侧 kick 通知远少于实际踢人数（非管理员权限限制），
    但收到 kick 说明批量踢人正在发生，可作为上游 QQNT 资源失控的提前预警。
    """
    if getattr(event, "notice_type", "") != "group_decrease":
        return
    if getattr(event, "sub_type", "") != "kick":
        return
    _record_kick(int(getattr(event, "group_id", 0) or 0))


def _bind_notice_handler(defn: Any) -> None:
    """将单个通知处理器绑定到 NoneBot on_notice。

    按 defn.notice_type 元数据过滤通知事件，未注册的 notice_type 一律忽略，
    避免无关通知事件（如群成员变动、文件上传等）误触发处理器。
    """
    matcher = on_notice()
    send_func, finish_func = _make_send_func(matcher)
    expected_type = getattr(defn, "notice_type", "") or ""

    @matcher.handle()
    async def _wrapped(event: OneBotNoticeEvent, bot: OneBotBot):
        if expected_type == "poke":
            # 戳一戳在 OneBot 协议中为 PokeNotifyEvent；非 poke 通知一律忽略
            if not isinstance(event, PokeNotifyEvent):
                _track_kick_if_decrease(event)
                return
            base_event = notice_event_from_onebot(event, str(bot.self_id))
        else:
            # 目前 notice_event_from_onebot 仅支持 poke 转换；
            # 注册其他 notice_type 时事件会被忽略，避免错误标注为 poke
            if getattr(event, "notice_type", "") != expected_type:
                return
            logger.warning(
                f"暂不支持的通知事件类型，已忽略: notice_type={expected_type!r}"
            )
            return
        adapter = OneBotBotAdapter(bot)
        await _safe_dispatch(matcher, "通知处理器", defn.handler(base_event, adapter, send_func, finish_func))


def bind_all() -> None:
    """
    将 dispatcher 中所有注册的 handler 绑定到 NoneBot 装饰器。

    必须在 nonebot.init() 和 adapter 注册之后、nonebot.run() 之前调用。
    bot.py 中的入口流程：
        1. nonebot.init(...)
        2. driver.register_adapter(ONEBOT_V11_ADAPTER)
        3. bind_all()        ← 在这里
        4. nonebot.run()
    """
    for name, defn in dispatcher.commands.items():
        _bind_command(name, defn)

    for defn in dispatcher.message_handlers:
        _bind_message_handler(defn)

    for defn in dispatcher.notice_handlers:
        _bind_notice_handler(defn)
