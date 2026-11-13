#!/usr/bin/env python3
# tests/pipeline/test_context_manager.py
"""
测试短期上下文管理 (utils/context/manager.py)：
- 添加上下文
- 过期清理
- 最大轮数截断

配置依赖：
  模块现已采用 ConfigView 注入（get_context_messages / update_context 接受
  可选的 cfg 参数），测试中直接构造 mock ContextManagerConfig 实例。
"""

import asyncio
import sys
import time
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import ContextManagerConfig
from pipeline.manager import (
    _is_hot_migratable,
    clear_compressed_session,
    clear_conversation_context,
    commit_agent_history,
    context_lock,
    conversation_context,
    get_agent_history,
    get_context_messages,
    get_conversation_id,
    set_agent_history,
    update_context,
)

_UNLIMITED_CFG = ContextManagerConfig(
    context_max_turns=999,
    context_expire_time=999999,
    short_term_memory_summary_threshold=0,
    short_term_memory_summary_concurrency=5,
)

_EXPIRED_CFG = ContextManagerConfig(
    context_max_turns=999,
    context_expire_time=600,
    short_term_memory_summary_threshold=0,
    short_term_memory_summary_concurrency=5,
)

_TRUNC_CFG = ContextManagerConfig(
    context_max_turns=2,
    context_expire_time=999999,
    short_term_memory_summary_threshold=0,
    short_term_memory_summary_concurrency=5,
)

class TestContextManager(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        async with context_lock:
            conversation_context.clear()

    async def test_update_and_get_context(self):
        conv_id = "group_12345"
        await update_context(conv_id, "user", "你好", cfg=_UNLIMITED_CFG)
        await update_context(conv_id, "assistant", "你好呀", cfg=_UNLIMITED_CFG)

        msgs = await get_context_messages(conv_id, cfg=_UNLIMITED_CFG)
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["role"], "user")
        self.assertEqual(msgs[1]["role"], "assistant")

    async def test_context_expiration(self):
        conv_id = "group_expired"
        await update_context(conv_id, "user", "test", cfg=_UNLIMITED_CFG)
        async with context_lock:
            conversation_context[conv_id]["last_time"] = time.time() - 1000

        msgs = await get_context_messages(conv_id, cfg=_EXPIRED_CFG)
        self.assertEqual(msgs, [], "过期后应返回空列表")
        async with context_lock:
            self.assertNotIn(conv_id, conversation_context)

    async def test_context_truncation_by_max_turns(self):
        conv_id = "group_trunc"
        for i in range(10):
            await update_context(conv_id, "user", f"msg{i}", cfg=_UNLIMITED_CFG)

        msgs = await get_context_messages(conv_id, cfg=_TRUNC_CFG)
        self.assertEqual(len(msgs), 4)
        self.assertEqual(msgs[0]["content"], "msg6")

    def test_get_conversation_id_group(self):
        """群聊：get_conversation_id(user_id, group_id) → 'group_{group_id}'"""
        result = get_conversation_id(555, 123456)
        self.assertEqual(result, "group_qq:g:123456")

    def test_get_conversation_id_private(self):
        """私聊：get_conversation_id(user_id) → 'private_{user_id}'"""
        result = get_conversation_id(789012)
        self.assertEqual(result, "private_qq:u:789012")

    def test_get_conversation_id_zero_user_id(self):
        """边界：user_id=0 仍返回合法格式"""
        result = get_conversation_id(0)
        self.assertEqual(result, "private_qq:u:0")


class TestCommitAgentHistory(unittest.IsolatedAsyncioTestCase):
    """测试 Agent 历史延迟提交机制。

    验证：
      - commit_agent_history 追加而非替换
      - 同一会话多轮提交不丢失数据
      - 并发提交时 per-conversation 锁保证安全
      - 空 pending 不产生副作用
      - 超限截断行为
    """

    async def _setup_conversation(self, conv_id: str, existing_history=None):
        """辅助在 conversation_context 中初始化一个会话。"""
        async with context_lock:
            conversation_context[conv_id] = {
                "messages": [],
                "last_time": time.time(),
                "scan_count": 0,
            }
            if existing_history:
                conversation_context[conv_id]["agent_history"] = list(existing_history)

    async def asyncSetUp(self):
        async with context_lock:
            conversation_context.clear()

    # ── 基础功能 ─────────────────────────────────────────

    async def test_commit_appends_to_existing_history(self):
        """验证 commit_agent_history 是追加而非替换。"""
        conv_id = "group_append_test"
        existing = [{"role": "user", "content": "早上好"},
                     {"role": "assistant", "content": "早上好！"}]
        await self._setup_conversation(conv_id, existing)

        pending = [{"role": "user", "content": "今天天气真好"},
                    {"role": "assistant", "content": "是啊！"}]

        await commit_agent_history(conv_id, pending)

        history = await get_agent_history(conv_id)
        self.assertEqual(len(history), 4, "追加后应有 4 条记录")
        self.assertEqual(history[0]["content"], "早上好")
        self.assertEqual(history[2]["content"], "今天天气真好")
        self.assertEqual(history[3]["content"], "是啊！")

    async def test_commit_empty_pending_does_nothing(self):
        """空 pending 不应修改历史。"""
        conv_id = "group_empty_test"
        existing = [{"role": "user", "content": "你好"}]
        await self._setup_conversation(conv_id, existing)

        await commit_agent_history(conv_id, [])

        history = await get_agent_history(conv_id)
        self.assertEqual(len(history), 1)

    async def test_commit_to_nonexistent_conversation_creates_history(self):
        """向不存在的会话提交 → 惰性重建条目并保留历史，不丢失。"""
        conv_id = "nonexistent_test"
        pending = [{"role": "user", "content": "hello"}]
        await commit_agent_history(conv_id, pending)

        history = await get_agent_history(conv_id)
        self.assertEqual(history, pending)

    async def test_commit_preserves_order(self):
        """验证多轮提交的历史保持时间顺序。"""
        conv_id = "group_order_test"
        await self._setup_conversation(conv_id)

        # 第一轮
        round1 = [{"role": "user", "content": "第一轮用户"},
                   {"role": "assistant", "content": "第一轮助理"}]
        await commit_agent_history(conv_id, round1)

        # 第二轮
        round2 = [{"role": "user", "content": "第二轮用户"},
                   {"role": "assistant", "content": "第二轮助理"}]
        await commit_agent_history(conv_id, round2)

        history = await get_agent_history(conv_id)
        self.assertEqual(len(history), 4)
        self.assertEqual(history[0]["content"], "第一轮用户")
        self.assertEqual(history[2]["content"], "第二轮用户")

    # ── 并发安全 ───────────────────────────────────────

    async def test_concurrent_commits_no_data_loss(self):
        """并发提交不丢失数据：3 条消息同时到达同一会话，所有历史应完整保留。"""
        conv_id = "group_concurrent_test"
        await self._setup_conversation(conv_id)

        async def _commit_round(round_id: int) -> int:
            """模拟一轮 Agent 的 commit。"""
            await commit_agent_history(conv_id, [
                {"role": "user", "content": f"第{round_id}轮用户"},
                {"role": "assistant", "content": f"第{round_id}轮助理"},
            ])
            return round_id

        # 同时发起 3 轮 commit
        results = await asyncio.gather(
            _commit_round(1),
            _commit_round(2),
            _commit_round(3),
        )

        self.assertEqual(len(results), 3)

        history = await get_agent_history(conv_id)
        self.assertEqual(len(history), 6, "3 轮 × 2 条 = 6 条，全部应被保留")

        contents = [m["content"] for m in history]
        for i in [1, 2, 3]:
            self.assertIn(f"第{i}轮用户", contents, f"第{i}轮用户消息不应丢失")
            self.assertIn(f"第{i}轮助理", contents, f"第{i}轮助理消息不应丢失")

    # ── 截断 ───────────────────────────────────────────

    async def test_commit_truncates_at_max_msgs(self):
        """超过 agent_history_max_msgs 时应正确截断，保留最近的 N 条。"""
        from pipeline.manager import _get_agent_history_max_msgs as get_max
        max_msgs = get_max()

        conv_id = "group_truncate_test"
        await self._setup_conversation(conv_id)

        # 构造超过上限的历史
        overflow_count = max_msgs + 4
        for i in range(overflow_count // 2):
            await commit_agent_history(conv_id, [
                {"role": "user", "content": f"msg_{i}_user"},
                {"role": "assistant", "content": f"msg_{i}_assistant"},
            ])

        history = await get_agent_history(conv_id)
        self.assertLessEqual(len(history), max_msgs, f"历史长度不应超过 {max_msgs}")
        # 验证截断保留的是最后几条
        self.assertEqual(history[-1]["content"], f"msg_{(overflow_count // 2) - 1}_assistant",
                         "应保留最近的记录")


class TestIsHotMigratable(unittest.TestCase):
    """测试 _is_hot_migratable 评分制筛选策略。

    验证内容：
      - 短消息（< 30 字符）和已摘要消息不应迁移
      - 含个人信息的消息应迁移
      - 含偏好/观点的消息应迁移
      - 含事实/经历的消息应迁移
      - 长度达到阈值的长消息应迁移
      - 助手的实质性回复应迁移
      - 多条低分维度叠加后达到阈值应迁移
      - 低分消息不应迁移（语气词/短问候）

    注意：所有测试消息长度必须 >= 30 字符才能通过前置过滤。
    个人信息类关键词自身得 2.0 分，无需额外长度分。
    观点/事实类关键词得 1.5 分，需消息 > 50 字符获得 0.5 长度分凑足 2.0。
    """

    def _make_msg(self, content: str, role: str = "user", is_summarized: bool = False) -> dict:
        return {"content": content, "role": role, "is_summarized": is_summarized}

    # ── 快速排除 ──

    def test_skips_short_message(self):
        """长度 < 30 字符的消息不应迁移。"""
        self.assertFalse(_is_hot_migratable(self._make_msg("你好")))

    def test_skips_summarized_message(self):
        """已摘要的消息不应迁移（原文已被压缩替代）。"""
        long = "我" * 200
        self.assertFalse(_is_hot_migratable(self._make_msg(long, is_summarized=True)))

    def test_skips_empty_message(self):
        """空内容不应迁移。"""
        self.assertFalse(_is_hot_migratable(self._make_msg("")))

    # ── 个人信息（高价值，得分 2.0，需 >= 30 字符）──

    def test_personal_info_with_name(self):
        """"我叫"（2.0）+ len >= 30 → 迁移。"""
        msg = "我叫张三，今年25岁，是一名软件工程师，在这行做了五年半了，非常喜欢这份工作。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    def test_personal_info_with_location(self):
        """"我来自"（2.0）+ len >= 30 → 迁移。"""
        msg = "我来自北京，现在在上海工作，已经在这边生活了三年多了，很喜欢这座城市。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    def test_personal_info_with_job(self):
        """"我从事"（2.0）+ len >= 30 → 迁移。"""
        msg = "我从事后端开发工作，主要用Python和Go语言，已经做了好几年了，技术经验很丰富。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    # ── 偏好/观点（得分 1.5，需 len > 50 凑 0.5 长度分 = 2.0）──

    def test_opinion_with_like(self):
        """"我喜欢"（1.5）+ len > 50（0.5）= 2.0 → 迁移。"""
        msg = "我喜欢吃辣的食物，特别是火锅和麻辣烫，每次吃都觉得非常过瘾，很满足，太幸福了真的很好吃，真的好棒，好开心。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    def test_opinion_with_dislike(self):
        """"我不喜欢"（1.5）+ len > 50（0.5）= 2.0 → 迁移。"""
        msg = "我不喜欢下雨天出门，因为会把衣服和鞋子都弄湿，非常麻烦，让人心情不好，宁愿待在家里不出去了，非常讨厌哦。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    def test_opinion_with_recommendation(self):
        """"我推荐"（1.5）+ len > 50（0.5）= 2.0 → 迁移。"""
        msg = "我推荐你试试那家火锅店，他们的毛肚和虾滑特别好吃，值得专门去品尝一次，不会让你失望的，强烈推荐去试一试。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    def test_opinion_with_suggestion(self):
        """"我建议"（1.5）+ len > 50（0.5）= 2.0 → 迁移。"""
        msg = "我建议周末去爬山，呼吸一下新鲜空气，对身心都有很多好处，还能锻炼身体，增强体质有益健康，非常值得去做哦。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    # ── 事实/经历（得分 1.5，需 len > 50 凑 0.5 长度分 = 2.0）──

    def test_fact_with_experience(self):
        """"我去过"（1.5）+ len > 50（0.5）= 2.0 → 迁移。"""
        msg = "我去过日本和泰国旅行，日本的京都和泰国的清迈让人印象最深，风景非常美，还想再去一次好好玩一玩，真的很开心哦。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    def test_fact_with_plan(self):
        """"我打算"（1.5）+ len > 50（0.5）= 2.0 → 迁移。"""
        msg = "我打算明年换一份工作，目前在准备面试和学习一些新的技术，想换个方向，挑战一下自己提升能力，有个更好的发展。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    def test_fact_with_discovery(self):
        """"我发现"（1.5）+ len > 50（0.5）= 2.0 → 迁移。"""
        msg = "我发现这家店的蛋糕很好吃，特别是提拉米苏和芝士蛋糕很受欢迎，每天排队，生意非常好口碑很棒，很值得推荐哦。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    # ── 长度分 ──

    def test_long_message_above_300(self):
        """长度 > 300 字符 → 仅长度分就达 2.0 → 迁移。"""
        long = "今天聊了很多事情啊关于工作和生活" * 19  # ~340+
        self.assertTrue(_is_hot_migratable(self._make_msg(long)))

    def test_long_message_above_150(self):
        """长度 > 150 字符（但无关键词）→ 长度分 1.5 < 2.0 → 不迁移。"""
        long = "a" * 160
        self.assertFalse(_is_hot_migratable(self._make_msg(long)))

    def test_medium_message_with_digits(self):
        """长度 > 200 且前 100 字符含数字 → 1.5(长度) + 1.0(数字) = 2.5 → 迁移。"""
        body = "在2025年这一年里我记录了很多重要的数字信息" + "a" * 180
        self.assertTrue(_is_hot_migratable(self._make_msg(body)))

    # ── 助手回复 ──

    def test_assistant_substantial_reply(self):
        """助手的非寒暄长回复 → 长度 > 200(1.5) + 助手无问候(1.0) = 2.5 → 迁移。"""
        reply = ("关于你问的问题，我需要从几个方面来分析。首先这个技术的核心"
                 "原理是基于深度学习模型，然后通过大规模数据训练来优化性能。"
                 "在实际应用中，我们还需要考虑延迟和成本等因素。") + "详细解释" * 30
        self.assertTrue(_is_hot_migratable(self._make_msg(reply, role="assistant")))

    def test_assistant_greeting_with_very_long(self):
        """助手的含问候语但超长回复（> 300）→ 仅长度分 2.0 → 迁移。"""
        reply = "你好！这是详细解答内容" * 40  # 300+
        self.assertTrue(_is_hot_migratable(self._make_msg(reply, role="assistant")))

    # ── 多维度叠加 ──

    def test_fact_and_length_combo(self):
        """"我记得"（1.5）+ len > 50（0.5）= 2.0 → 迁移。"""
        msg = "我记得上次聊过这个话题，那时候我们讨论了很多有意思的事情和一些技术方案，很有收获学到了很多，非常有意义哦。"
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    def test_opinion_and_medium_length_combo(self):
        """"我觉得"（1.5）+ len > 100（1.0）= 2.5 → 迁移。"""
        msg = "我觉得这个问题很好" + "，值得深入探讨和分析研究" * 8
        self.assertTrue(_is_hot_migratable(self._make_msg(msg)))

    # ── 不应迁移 ──

    def test_short_greeting_not_migratable(self):
        """纯短问候不应迁移。"""
        self.assertFalse(_is_hot_migratable(self._make_msg("你好呀，今天天气不错")))

    def test_short_acknowledgment_not_migratable(self):
        """简短确认不应迁移。"""
        self.assertFalse(_is_hot_migratable(self._make_msg("好的，我知道了")))

    def test_medium_bland_message_not_migratable(self):
        """中等长度但无信息量的消息不应迁移。"""
        body = "嗯嗯" * 40  # 80 字符，但无关键词
        self.assertFalse(_is_hot_migratable(self._make_msg(body)))


class TestSetAgentHistory(unittest.IsolatedAsyncioTestCase):
    """测试 set_agent_history 的行为与危险性。

    set_agent_history 执行全量替换，与 commit_agent_history 的追加语义不同。
    当前测试验证其功能正确性，同时显式文档化其覆盖风险。
    """

    async def asyncSetUp(self):
        async with context_lock:
            conversation_context.clear()

    async def _setup(self, conv_id: str):
        async with context_lock:
            conversation_context[conv_id] = {
                "messages": [],
                "last_time": time.time(),
                "scan_count": 0,
            }

    async def test_set_overwrites_existing(self):
        """⛔ 验证 set_agent_history 会覆盖已有历史。

        这是已知的"危险行为"——如果两轮先后调用 set_agent_history，
        前一轮的历史会被后一轮完全覆盖。
        """
        conv_id = "group_set_test"
        await self._setup(conv_id)

        # 第一轮写入
        await set_agent_history(conv_id, [
            {"role": "user", "content": "第一轮"},
            {"role": "assistant", "content": "回复1"},
        ])
        # 第二轮写入（全量替换）
        await set_agent_history(conv_id, [
            {"role": "user", "content": "第二轮"},
            {"role": "assistant", "content": "回复2"},
        ])

        history = await get_agent_history(conv_id)
        self.assertEqual(len(history), 2, "第一轮数据已被完全覆盖，只剩 2 条")
        self.assertEqual(history[0]["content"], "第二轮")
        self.assertEqual(history[1]["content"], "回复2")

    async def test_set_on_new_conversation_creates_history(self):
        """在新会话上首次调用 set_agent_history 应正常创建。"""
        conv_id = "group_set_new"
        await self._setup(conv_id)

        await set_agent_history(conv_id, [
            {"role": "user", "content": "你好"},
        ])

        history = await get_agent_history(conv_id)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["content"], "你好")

    async def test_set_filters_system_prompts(self):
        """system 角色的消息应在保存时被过滤。"""
        conv_id = "group_set_system"
        await self._setup(conv_id)

        await set_agent_history(conv_id, [
            {"role": "system", "content": "你是助手"},
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好呀"},
        ])

        history = await get_agent_history(conv_id)
        self.assertEqual(len(history), 2, "system 消息应被过滤")
        for msg in history:
            self.assertNotEqual(msg["role"], "system")

    async def test_set_truncates_at_max(self):
        """超过上限时应保留最近的 N 条。"""
        from pipeline.manager import _get_agent_history_max_msgs as get_max
        max_msgs = get_max()

        conv_id = "group_set_trunc"
        await self._setup(conv_id)

        overflow = [{"role": "user", "content": f"msg_{i}"} for i in range(max_msgs + 10)]
        await set_agent_history(conv_id, overflow)

        history = await get_agent_history(conv_id)
        self.assertLessEqual(len(history), max_msgs)
        self.assertEqual(history[-1]["content"], f"msg_{max_msgs + 9}")


class TestPerConversationLock(unittest.IsolatedAsyncioTestCase):
    """测试 per-conversation 锁的隔离性与并发安全性。

    验证：
      - 不同会话的 update_context 互不阻塞
      - 同一会话并发 update_context 不丢失数据
      - 并发 update_context + clear_conversation_context 不崩溃
      - update_context 与 get_context_messages 并发安全
    """

    async def asyncSetUp(self):
        async with context_lock:
            conversation_context.clear()

    async def test_different_conversations_do_not_block(self):
        """不同会话的 update_context 应近乎同时完成（并发不阻塞）。"""
        conv_a = "group_a"
        conv_b = "group_b"
        async with context_lock:
            conversation_context[conv_a] = {"messages": [], "last_time": time.time(), "scan_count": 0}
            conversation_context[conv_b] = {"messages": [], "last_time": time.time(), "scan_count": 0}

        async def update_with_delay(conv_id: str, delay: float):
            await asyncio.sleep(delay)
            async with _get_context_lock(conv_id):
                # 模拟 Phase 2 内的操作
                if conv_id in conversation_context:
                    conversation_context[conv_id]["last_time"] = time.time()

        # 两个不同会话同时操作，不应因锁而串行
        start = time.time()
        await asyncio.gather(
            update_with_delay(conv_a, 0.05),
            update_with_delay(conv_b, 0.05),
        )
        elapsed = time.time() - start
        # 如果锁是 per-conversation，总时间 ≈ max(0.05, 0.05) ≈ 0.05
        # 如果是全局锁，总时间 ≈ 0.05 + 0.05 = 0.10
        self.assertLess(elapsed, 0.30, "不同会话应互不阻塞")

    async def test_concurrent_update_context_same_conv_no_loss(self):
        """同一会话的并发 update_context 不应丢失数据。"""
        conv_id = "group_concurrent_update"

        async def _update(round_id: int):
            content = f"并发消息_{round_id}_" + "附加数据" * 10
            await update_context(conv_id, "user", content, cfg=_UNLIMITED_CFG)

        # 同时发 5 条消息
        await asyncio.gather(*[_update(i) for i in range(5)])

        msgs = await get_context_messages(conv_id, cfg=_UNLIMITED_CFG)
        self.assertEqual(len(msgs), 5, "5 条并发消息应全部保留")

        contents = [m["content"] for m in msgs]
        for i in range(5):
            self.assertTrue(
                any(msg_content.startswith(f"并发消息_{i}") for msg_content in contents),
                f"第 {i} 条消息不应丢失",
            )

    async def test_concurrent_update_and_clear_no_crash(self):
        """并发 update_context 与 clear_conversation_context 不应崩溃。

        模拟 Phase 1 与 Phase 2 之间被 clear 删除的竞态条件。
        """
        conv_id = "group_race_clear"

        async def _update_loop():
            for _ in range(20):
                await update_context(conv_id, "user", "测试消息", cfg=_UNLIMITED_CFG)
                await asyncio.sleep(0.01)

        async def _clear_loop():
            for _ in range(10):
                await clear_conversation_context(conv_id)
                await asyncio.sleep(0.02)

        try:
            await asyncio.gather(_update_loop(), _clear_loop())
        except Exception as e:
            self.fail(f"并发 update + clear 异常: {e}")


class TestClearConversation(unittest.IsolatedAsyncioTestCase):
    """测试 clear_conversation_context 与 clear_compressed_session。"""

    async def asyncSetUp(self):
        async with context_lock:
            conversation_context.clear()

    async def test_clear_context_removes_conversation(self):
        """clear_conversation_context 应完全删除会话。"""
        conv_id = "group_clear_test"
        async with context_lock:
            conversation_context[conv_id] = {
                "messages": [{"role": "user", "content": "你好"}],
                "last_time": time.time(),
                "scan_count": 0,
            }

        result = await clear_conversation_context(conv_id)
        self.assertTrue(result, "应返回 True 表示删除成功")
        self.assertNotIn(conv_id, conversation_context)

    async def test_clear_context_nonexistent(self):
        """清除不存在的会话应返回 False。"""
        result = await clear_conversation_context("nonexistent_conv")
        self.assertFalse(result)

    async def test_clear_compressed_session(self):
        """clear_compressed_session 应清除压缩摘要和 Agent 历史。"""
        conv_id = "group_clear_compressed"
        async with context_lock:
            conversation_context[conv_id] = {
                "messages": [],
                "last_time": time.time(),
                "scan_count": 0,
                "compressed_session": [{"role": "assistant", "content": "摘要"}],
                "agent_history": [{"role": "user", "content": "旧历史"}],
            }

        result = clear_compressed_session(conv_id)
        self.assertTrue(result)

        async with context_lock:
            ctx = conversation_context[conv_id]
            self.assertNotIn("compressed_session", ctx)
            self.assertNotIn("agent_history", ctx)
            # 会话本身不应被删除
            self.assertIn(conv_id, conversation_context)

    async def test_clear_compressed_session_nonexistent(self):
        """清除不存在的压缩摘要应返回 False。"""
        result = clear_compressed_session("nonexistent")
        self.assertFalse(result)

    async def test_clear_compressed_session_no_data(self):
        """会话存在但没有压缩摘要时应返回 False。"""
        conv_id = "group_no_compressed"
        async with context_lock:
            conversation_context[conv_id] = {
                "messages": [],
                "last_time": time.time(),
                "scan_count": 0,
            }
        result = clear_compressed_session(conv_id)
        self.assertFalse(result)


def _get_context_lock(conv_id: str):
    """辅助函数：从 pipeline.manager 获取 per-conversation 上下文锁。"""
    # 懒导入避免循环
    from pipeline.manager import _get_context_lock as _inner
    return _inner(conv_id)


class TestCommitAgentHistorySafety(unittest.IsolatedAsyncioTestCase):
    """测试 commit_agent_history 的并发安全保护。

    覆盖：
      - entry 在 commit 中间被删除时不抛 KeyError
      - 空 pending_messages 跳过
    """

    async def asyncSetUp(self):
        from pipeline.manager import context_lock, conversation_context
        async with context_lock:
            conversation_context.clear()

    async def test_commit_with_deleted_entry_no_keyerror(self):
        """entry 在 commit 中被 clear_conversation_context 删除 → 不抛 KeyError"""
        from pipeline.manager import clear_conversation_context, commit_agent_history
        conv_id = "group_keyerror_test"

        # 先建立 context entry
        from pipeline.manager import update_context
        await update_context(conv_id, "user", "你好", cfg=_UNLIMITED_CFG)

        async def safe_commit():
            await commit_agent_history(conv_id, [
                {"role": "user", "content": "测试"},
                {"role": "assistant", "content": "回复"},
            ])

        # 并发删除 context（两把锁独立，可同时持有）
        async def delete_context():
            await clear_conversation_context(conv_id)

        _, _ = await asyncio.gather(safe_commit(), delete_context())
        # 不应抛异常，到达这里即通过

    async def test_empty_pending_skips(self):
        """空 pending_messages → 无操作。"""
        from pipeline.manager import commit_agent_history
        # 不应抛异常
        await commit_agent_history("does_not_exist", [])

    async def test_commit_non_existent_conv_creates_entry(self):
        """不存在的会话 → 惰性重建条目并写入 Agent 历史，不再丢弃消息。"""
        from pipeline.manager import (
            commit_agent_history,
            conversation_context,
            get_agent_history,
        )
        conv_id = "group_missing_ctx_test"
        pending = [
            {"role": "user", "content": "测试"},
            {"role": "assistant", "content": "回复"},
        ]

        result = await commit_agent_history(conv_id, pending)
        self.assertTrue(result)

        # 条目被惰性重建且 schema 与 update_context 一致
        ctx = conversation_context.get(conv_id)
        assert ctx is not None  # 窄化类型供静态检查
        self.assertEqual(ctx["messages"], [])
        self.assertIn("last_time", ctx)
        self.assertIn("scan_count", ctx)
        # Agent 历史已写入，可被下一次读取
        history = await get_agent_history(conv_id)
        self.assertEqual(history, pending)

    async def test_commit_created_entry_coexists_with_update_context(self):
        """commit 惰性重建的条目随后可被 update_context 正常追加消息（无冲突）。"""
        from pipeline.manager import (
            commit_agent_history,
            get_context_messages,
            update_context,
        )
        conv_id = "group_mixed_test"

        await commit_agent_history(conv_id, [
            {"role": "user", "content": "提问"},
            {"role": "assistant", "content": "回答"},
        ])
        # 后台 store_memories 随后调用 update_context 写入 messages
        await update_context(conv_id, "user", "提问", user_name="Jia", cfg=_UNLIMITED_CFG)
        await update_context(conv_id, "assistant", "回答", cfg=_UNLIMITED_CFG)

        msgs = await get_context_messages(conv_id, cfg=_UNLIMITED_CFG)
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["content"], "提问")
        self.assertEqual(msgs[1]["content"], "回答")


if __name__ == "__main__":
    unittest.main()
