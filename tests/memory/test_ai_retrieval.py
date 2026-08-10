"""
测试 AI 驱动记忆检索 (P1-3.x)

覆盖：
  1. Mock LLMService，测试检索计划生成
  2. 测试相关性判断的阈值逻辑
  3. 测试缺失检测的触发条件
  4. 测试降级路径（AI 检索失败回退到 FTS5）
"""

import json
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from memory.ai_retrieval import AIRetrievalGateway, RetrievalPlan

# =============================================================================
# Mock Objects
# =============================================================================


class MockLLMService:
    """模拟 LLM 服务，根据调用内容返回预设响应。"""

    def __init__(self):
        self.call_count = 0
        self.last_messages = None
        self.last_model = None
        self.last_kwargs: dict = {}

    async def call(self, messages: list, model: str, **kwargs) -> str:
        """模拟 LLM 调用，根据 prompt 内容返回不同响应。"""
        self.call_count += 1
        self.last_messages = messages
        self.last_model = model
        self.last_kwargs = kwargs

        prompt = messages[0]["content"] if messages else ""

        # 分析上下文 prompt -> 返回检索计划
        if "记忆检索分析师" in prompt:
            return json.dumps({
                "search_queries": ["小明最喜欢的食物", "小明饮食习惯"],
                "entities": ["小明"],
                "reasoning": "用户询问小明喜欢的食物，需要检索相关记忆",
            })

        # 相关性判断 prompt -> 返回分数
        if "相关性判断专家" in prompt:
            if "辣条" in prompt:
                return "0.9"
            if "米饭" in prompt:
                return "0.6"
            if "无关" in prompt:
                return "0.1"
            return "0.5"

        # 缺失检测 prompt -> 返回 true/false
        if "记忆完整性分析专家" in prompt:
            # 根据用户问题内容判断：包含"充分"关键词的问题视为已充分
            if "小明喜欢吃什么" in prompt:
                return "false"
            return "true"

        return ""


class MockLLMServiceBroken:
    """模拟会抛出异常的 LLM 服务，用于测试降级路径。"""

    async def call(self, messages: list, model: str, **kwargs) -> str:
        raise RuntimeError("LLM API 调用失败")


class MockLLMServiceTruncated(MockLLMService):
    """模拟返回被 max_tokens 截断 JSON 的 LLM（检索计划场景）。"""

    async def call(self, messages: list, model: str, **kwargs) -> str:
        self.call_count += 1
        self.last_messages = messages
        self.last_model = model
        self.last_kwargs = kwargs
        full = json.dumps({
            "search_queries": ["小明最喜欢的食物", "小明饮食习惯"],
            "entities": ["小明"],
            "reasoning": "用户询问小明喜欢的食物，需要检索相关记忆",
        }, ensure_ascii=False)
        # 在 reasoning 字符串值中间截断，模拟 max_tokens 截断
        marker = '"reasoning": "'
        return full[: full.index(marker) + len(marker)]


class MockLLMServiceGarbage:
    """模拟返回不可解析内容的 LLM。"""

    async def call(self, messages: list, model: str, **kwargs) -> str:
        return "完全不是 JSON 的内容 {{{"


class MockConfig:
    """模拟配置对象，包含 AI 检索所需字段。"""

    def __init__(self, **overrides):
        self.enable_ai_retrieval = True
        self.ai_retrieval_model = "deepseek-v4-flash"
        self.ai_retrieval_temperature = 0.1
        self.ai_retrieval_max_queries = 3
        self.ai_retrieval_enable_gap_detection = True
        self.ai_retrieval_gap_max_retries = 2
        self.ai_retrieval_relevance_threshold = 0.3
        for k, v in overrides.items():
            if hasattr(self, k):
                setattr(self, k, v)


# =============================================================================
# Test Cases
# =============================================================================


class TestAIRetrievalPlan(unittest.TestCase):
    """测试检索计划生成 (Step 3.1)"""

    def setUp(self):
        self.llm = MockLLMService()
        self.gateway = AIRetrievalGateway(self.llm)
        self.cfg = MockConfig()

    def test_analyze_context_returns_plan(self):
        """验证 analyze_context 返回 RetrievalPlan 实例"""
        import asyncio
        plan = asyncio.run(
            self.gateway.analyze_context(["之前聊过小明"], "小明喜欢吃什么", self.cfg)
        )
        self.assertIsInstance(plan, RetrievalPlan)
        self.assertGreater(len(plan.search_queries), 0)
        self.assertIn("小明", str(plan.entities))

    def test_analyze_context_uses_correct_model(self):
        """验证使用了配置中的 model"""
        import asyncio
        cfg = MockConfig(ai_retrieval_model="custom-model")
        asyncio.run(
            self.gateway.analyze_context([], "测试", cfg)
        )
        self.assertEqual(self.llm.last_model, "custom-model")

    def test_analyze_context_uses_correct_temperature(self):
        """验证使用了配置中的 temperature"""
        import asyncio
        cfg = MockConfig(ai_retrieval_temperature=0.05)
        asyncio.run(
            self.gateway.analyze_context([], "测试", cfg)
        )
        self.assertEqual(self.llm.last_kwargs.get("temperature"), 0.05)

    def test_analyze_context_fallback_on_exception(self):
        """验证 LLM 调用失败时降级返回包含原始查询的计划"""
        broken = AIRetrievalGateway(MockLLMServiceBroken())
        import asyncio
        plan = asyncio.run(
            broken.analyze_context([], "原始查询", self.cfg)
        )
        self.assertIsInstance(plan, RetrievalPlan)
        self.assertIn("原始查询", plan.search_queries)

    def test_analyze_context_repairs_truncated_json(self):
        """LLM 输出被 max_tokens 截断时，检索计划恢复出有效查询而非空查询"""
        gateway = AIRetrievalGateway(MockLLMServiceTruncated())
        import asyncio
        plan = asyncio.run(
            gateway.analyze_context(["之前聊过小明"], "小明喜欢吃什么", self.cfg)
        )
        self.assertIsInstance(plan, RetrievalPlan)
        self.assertIn("小明最喜欢的食物", plan.search_queries)
        self.assertIn("小明", plan.entities)

    def test_analyze_context_bad_json_falls_back_to_original_query(self):
        """LLM 返回不可修复内容时，降级为原始查询而非空查询"""
        gateway = AIRetrievalGateway(MockLLMServiceGarbage())
        import asyncio
        plan = asyncio.run(
            gateway.analyze_context(["历史"], "原始查询ABC", self.cfg)
        )
        self.assertIsInstance(plan, RetrievalPlan)
        self.assertEqual(plan.search_queries, ["原始查询ABC"])

    def test_empty_history(self):
        """验证对话历史为空时仍能正常生成计划"""
        import asyncio
        plan = asyncio.run(
            self.gateway.analyze_context([], "测试", self.cfg)
        )
        self.assertIsInstance(plan, RetrievalPlan)
        self.assertGreater(len(plan.search_queries), 0)


class TestAIRetrievalRelevance(unittest.TestCase):
    """测试 AI 相关性判断 (Step 3.1)"""

    def setUp(self):
        self.llm = MockLLMService()
        self.gateway = AIRetrievalGateway(self.llm)
        self.cfg = MockConfig()

    def test_judge_relevance_high_score(self):
        """验证高度相关的文档获得高分"""
        import asyncio
        docs = ["小明最爱吃辣条，每次都很开心"]
        scored = asyncio.run(
            self.gateway.judge_relevance("小明喜欢吃什么", docs, self.cfg)
        )
        self.assertEqual(len(scored), 1)
        doc, score = scored[0]
        self.assertGreaterEqual(score, 0.8)

    def test_judge_relevance_low_score(self):
        """验证低相关的文档获得低分"""
        import asyncio
        docs = ["这是一条无关的记忆内容"]
        scored = asyncio.run(
            self.gateway.judge_relevance("小明喜欢吃什么", docs, self.cfg)
        )
        self.assertEqual(len(scored), 1)
        doc, score = scored[0]
        self.assertLess(score, 0.5)

    def test_judge_relevance_threshold_filtering(self):
        """验证低于阈值的文档被过滤"""
        import asyncio
        docs = [
            "小明最爱吃辣条，每次都很开心",  # 高分
            "这是一条无关的记忆内容",         # 低分
        ]
        scored = asyncio.run(
            self.gateway.judge_relevance("小明喜欢吃什么", docs, self.cfg)
        )
        self.assertEqual(len(scored), 2)
        threshold = self.cfg.ai_retrieval_relevance_threshold  # 0.3
        filtered = [doc for doc, score in scored if score >= threshold]
        self.assertEqual(len(filtered), 1)  # 只有高分文档通过

    def test_judge_relevance_empty_docs(self):
        """验证空文档列表返回空结果"""
        import asyncio
        scored = asyncio.run(
            self.gateway.judge_relevance("查询", [], self.cfg)
        )
        self.assertEqual(scored, [])

    def test_judge_relevance_fallback_on_exception(self):
        """验证 LLM 调用失败时保留文档并给中间分数"""
        broken = AIRetrievalGateway(MockLLMServiceBroken())
        import asyncio
        docs = ["测试文档"]
        scored = asyncio.run(
            broken.judge_relevance("查询", docs, self.cfg)
        )
        self.assertEqual(len(scored), 1)
        doc, score = scored[0]
        self.assertEqual(score, 0.5)  # 失败时默认 0.5


class TestAIRetrievalGapDetection(unittest.TestCase):
    """测试记忆缺失检测 (Step 3.1)"""

    def setUp(self):
        self.llm = MockLLMService()
        self.gateway = AIRetrievalGateway(self.llm)
        self.cfg = MockConfig(ai_retrieval_enable_gap_detection=True)

    def test_detect_gap_returns_false_when_sufficient(self):
        """验证当检索结果充分时返回 False"""
        import asyncio
        # MockLLMService 在包含"充分"的 prompt 中返回 false
        result = asyncio.run(
            self.gateway.detect_gap("小明喜欢吃什么", ["小明喜欢辣条"], self.cfg)
        )
        self.assertFalse(result)

    def test_detect_gap_returns_true_when_insufficient(self):
        """验证当检索结果不足时返回 True"""
        import asyncio
        # 不包含"充分"关键词时返回 true
        result = asyncio.run(
            self.gateway.detect_gap("复杂问题", ["仅有的一点信息"], self.cfg)
        )
        self.assertTrue(result)

    def test_detect_gap_empty_docs(self):
        """验证文档为空时返回 True（需要补充）"""
        import asyncio
        result = asyncio.run(
            self.gateway.detect_gap("查询", [], self.cfg)
        )
        self.assertTrue(result)

    def test_detect_gap_fallback_on_exception(self):
        """验证 LLM 调用失败时默认不补充"""
        broken = AIRetrievalGateway(MockLLMServiceBroken())
        import asyncio
        result = asyncio.run(
            broken.detect_gap("查询", ["文档"], self.cfg)
        )
        self.assertFalse(result)  # 失败时返回 False


class TestAIRetrievalParseHelpers(unittest.TestCase):
    """测试内部解析辅助方法"""

    def setUp(self):
        self.gateway = AIRetrievalGateway(MockLLMService())

    def test_parse_plan_valid_json(self):
        """验证有效 JSON 被正确解析"""
        raw = '{"search_queries": ["q1", "q2"], "entities": ["e1"], "reasoning": "test"}'
        plan = self.gateway._parse_plan(raw, 5)
        self.assertEqual(len(plan.search_queries), 2)
        self.assertEqual(plan.entities, ["e1"])
        self.assertEqual(plan.reasoning, "test")

    def test_parse_plan_with_markdown(self):
        """验证被 markdown 包裹的 JSON 被正确提取"""
        raw = '```json\n{"search_queries": ["q1"], "entities": ["e1"], "reasoning": "test"}\n```'
        plan = self.gateway._parse_plan(raw, 5)
        self.assertEqual(len(plan.search_queries), 1)
        self.assertEqual(plan.entities, ["e1"])

    def test_parse_plan_max_queries(self):
        """验证 max_queries 限制生效"""
        raw = '{"search_queries": ["q1", "q2", "q3", "q4"], "entities": [], "reasoning": ""}'
        plan = self.gateway._parse_plan(raw, 2)
        self.assertEqual(len(plan.search_queries), 2)

    def test_parse_plan_invalid_json(self):
        """验证无效 JSON 返回空计划（无降级查询时为空列表，传入则降级为原查询）"""
        plan = self.gateway._parse_plan("not json at all", 5)
        self.assertIsInstance(plan, RetrievalPlan)
        self.assertEqual(plan.search_queries, [])

        plan2 = self.gateway._parse_plan("not json at all", 5, fallback_query="原始查询")
        self.assertEqual(plan2.search_queries, ["原始查询"])

    def test_parse_score_valid(self):
        """验证有效分数被正确解析"""
        self.assertEqual(self.gateway._parse_score("0.75"), 0.75)
        self.assertEqual(self.gateway._parse_score("1.0"), 1.0)
        self.assertEqual(self.gateway._parse_score("0.0"), 0.0)

    def test_parse_score_clamped(self):
        """验证超出范围的分数被裁剪"""
        self.assertEqual(self.gateway._parse_score("1.5"), 1.0)
        self.assertEqual(self.gateway._parse_score("-0.5"), 0.0)

    def test_parse_score_invalid(self):
        """验证无效分数返回默认值"""
        self.assertEqual(self.gateway._parse_score("abc"), 0.5)


class TestAIRetrievalDegradation(unittest.TestCase):
    """测试降级路径 (Step 3.3 约束)"""

    def test_analyze_context_degradation(self):
        """验证 AI 分析失败时降级为原始查询"""
        broken = AIRetrievalGateway(MockLLMServiceBroken())
        import asyncio
        plan = asyncio.run(
            broken.analyze_context(["历史"], "原始问题", MockConfig())
        )
        self.assertIn("原始问题", plan.search_queries)

    def test_judge_relevance_degradation(self):
        """验证相关性判断失败时保留文档（给中等分数）"""
        broken = AIRetrievalGateway(MockLLMServiceBroken())
        import asyncio
        docs = ["文档1", "文档2"]
        scored = asyncio.run(
            broken.judge_relevance("查询", docs, MockConfig())
        )
        self.assertEqual(len(scored), 2)
        for _, score in scored:
            self.assertEqual(score, 0.5)

    def test_detect_gap_degradation(self):
        """验证缺失检测失败时默认不补充"""
        broken = AIRetrievalGateway(MockLLMServiceBroken())
        import asyncio
        result = asyncio.run(
            broken.detect_gap("查询", ["文档"], MockConfig())
        )
        self.assertFalse(result)


class TestAIRetrievalGatewayInit(unittest.TestCase):
    """测试 AIRetrievalGateway 初始化"""

    def test_init_with_llm_service(self):
        """验证可以正常初始化"""
        llm = MockLLMService()
        gateway = AIRetrievalGateway(llm)
        self.assertIsNotNone(gateway._llm)
        self.assertEqual(gateway._llm, llm)


if __name__ == "__main__":
    unittest.main()
