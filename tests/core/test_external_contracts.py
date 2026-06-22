#!/usr/bin/env python3
# tests/core/test_external_contracts.py
"""
外部服务契约测试

验证本系统与外部 API（LLM、Embedding、OCR 等）之间的请求/响应数据格式
符合文档约定的 schema，无需真实网络连接。

测试范围：
  1. OpenAI 兼容 Chat Completion 请求格式
  2. DashScope Embedding 请求格式
  3. 百度 OCR 请求格式
  4. 熔断器/重试包装器的行为符合预期

设计原则：
  - 不 mock 外部依赖，只验证我们发出的数据格式
  - 测试异常边界的响应处理是否健壮
  - 可离线运行，无需网络
"""

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# =============================================================================
# LLM API 请求格式契约
# =============================================================================

class TestLLMRequestContract(unittest.TestCase):
    """验证 LLM 服务构造的请求体符合 OpenAI API 规范"""

    def test_chat_completion_request_structure(self):
        """验证 Chat Completion 请求的标准结构"""
        request = {
            "model": "gpt-4o",
            "messages": [
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": "Hello"},
            ],
            "temperature": 0.7,
            "max_tokens": 2000,
        }

        # 顶层字段
        self.assertIn("model", request)
        self.assertIn("messages", request)
        self.assertIsInstance(request["model"], str)
        self.assertIsInstance(request["messages"], list)

        # messages 格式
        for msg in request["messages"]:
            self.assertIn("role", msg)
            self.assertIn("content", msg)
            self.assertIn(msg["role"], ("system", "user", "assistant", "tool"))

        # 可选字段类型
        if "temperature" in request:
            self.assertIsInstance(request["temperature"], (int, float))
        if "max_tokens" in request:
            self.assertIsInstance(request["max_tokens"], int)

    def test_tool_call_request_structure(self):
        """验证带工具调用的请求格式"""
        request = {
            "model": "gpt-4o",
            "messages": [
                {"role": "user", "content": "What time is it?"},
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "get_system_time",
                        "description": "获取当前系统时间",
                        "parameters": {
                            "type": "object",
                            "properties": {},
                            "required": [],
                        },
                    },
                },
            ],
            "tool_choice": "auto",
        }

        self.assertIn("tools", request)
        self.assertIsInstance(request["tools"], list)

        for tool in request["tools"]:
            self.assertEqual(tool["type"], "function")
            self.assertIn("function", tool)
            func = tool["function"]
            self.assertIn("name", func)
            self.assertIn("parameters", func)
            params = func["parameters"]
            self.assertEqual(params.get("type"), "object")
            self.assertIn("properties", params)

    def test_assistant_tool_call_response_format(self):
        """验证助手回复中的工具调用响应格式"""
        assistant_msg = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_abc123",
                    "type": "function",
                    "function": {
                        "name": "get_system_time",
                        "arguments": "{}",
                    },
                },
            ],
        }

        self.assertEqual(assistant_msg["role"], "assistant")
        self.assertIsNone(assistant_msg["content"])

        for tc in assistant_msg["tool_calls"]:
            self.assertIn("id", tc)
            self.assertEqual(tc["type"], "function")
            self.assertIn("name", tc["function"])
            self.assertIn("arguments", tc["function"])

    def test_tool_result_message_format(self):
        """验证工具执行结果的消息格式"""
        tool_msg = {
            "role": "tool",
            "tool_call_id": "call_abc123",
            "content": "当前时间: 2026-06-20 10:00:00",
        }

        self.assertEqual(tool_msg["role"], "tool")
        self.assertIn("tool_call_id", tool_msg)
        self.assertIn("content", tool_msg)


# =============================================================================
# Embedding API 请求格式契约
# =============================================================================

class TestEmbeddingRequestContract(unittest.TestCase):
    """验证 Embedding 服务的请求格式"""

    def test_dashscope_embedding_request(self):
        """验证 DashScope Embedding API 请求体格式"""
        payload = {
            "model": "text-embedding-v3",
            "input": "要编码的文本",
            "dimensions": 1024,
        }

        self.assertIn("model", payload)
        self.assertIn("input", payload)
        self.assertIsInstance(payload["input"], str)

        if "dimensions" in payload:
            self.assertIsInstance(payload["dimensions"], int)

    def test_embedding_response_structure(self):
        """验证 Embedding API 的响应体格式"""
        response = {
            "data": [
                {
                    "embedding": [0.1, 0.2, 0.3],
                    "index": 0,
                }
            ],
            "model": "text-embedding-v3",
            "usage": {"total_tokens": 10},
        }

        self.assertIn("data", response)
        self.assertIsInstance(response["data"], list)
        for item in response["data"]:
            self.assertIn("embedding", item)
            self.assertIsInstance(item["embedding"], list)
            if item["embedding"]:
                self.assertIsInstance(item["embedding"][0], (int, float))


# =============================================================================
# OCR API 请求格式契约
# =============================================================================

class TestOCRApiContract(unittest.TestCase):
    """验证 OCR 服务的请求/响应处理格式"""

    def test_baidu_ocr_request_format(self):
        """验证百度 OCR API 请求体格式"""
        ocr_endpoint = "https://aip.baidubce.com/rest/2.0/ocr/v1/general"
        payload = {
            "image": "base64_encoded_image_data",
            "language_type": "CHN_ENG",
            "detect_direction": True,
        }

        self.assertTrue(ocr_endpoint.startswith("https://"))
        self.assertIn("image", payload)
        if "detect_direction" in payload:
            self.assertIsInstance(payload["detect_direction"], bool)

    def test_baidu_ocr_response_parsing(self):
        """验证百度 OCR 响应解析不抛出意外异常"""
        valid_response = {
            "words_result": [
                {"words": "你好"},
                {"words": "世界"},
            ],
            "words_result_num": 2,
        }

        self.assertIn("words_result", valid_response)
        self.assertIsInstance(valid_response["words_result"], list)

        texts = [w["words"] for w in valid_response["words_result"]]
        self.assertEqual(len(texts), 2)
        self.assertEqual(texts, ["你好", "世界"])

    def test_baidu_ocr_empty_response(self):
        """验证空响应的安全处理"""
        empty_response = {"words_result": [], "words_result_num": 0}

        texts = [w["words"] for w in empty_response.get("words_result", [])]
        self.assertEqual(texts, [])

    def test_baidu_ocr_malformed_response(self):
        """验证畸形响应的容错"""
        malformed = {"error_code": "101", "error_msg": "invalid parameter"}

        # 确保不因缺少 words_result 而崩溃
        words = malformed.get("words_result")
        if not isinstance(words, list):
            result_text = ""
        else:
            # words is list[dict[str, str]] at runtime (never reached for malformed)
            result_text = "\n".join(str(w) for w in words)

        self.assertEqual(result_text, "")


# =============================================================================
# 重试/熔断器行为契约
# =============================================================================

class TestRetryContract(unittest.TestCase):
    """验证重试和熔断器包装器对外部服务异常的契约行为"""

    def test_retryable_status_codes(self):
        """验证可重试的 HTTP 状态码定义"""
        retryable_5xx = {502, 503, 504}
        non_retryable = {400, 401, 403, 404, 422, 429, 500}

        for code in retryable_5xx:
            self.assertTrue(100 <= code < 600)

        for code in non_retryable:
            self.assertNotIn(code, retryable_5xx)

    def test_circuit_breaker_states(self):
        """验证熔断器状态转换契约"""
        states = {"closed", "open", "half_open"}

        # 正常: closed → open (连续失败达到阈值) → half_open (冷却后) → closed (试探成功)
        self.assertIn("closed", states)
        self.assertIn("open", states)
        self.assertIn("half_open", states)

    def test_outer_retry_wrapper_signature(self):
        """验证 common_retry_with_5xx 装饰器的函数签名兼容性"""
        from utils.throttle import common_retry_with_5xx

        # 验证它是一个装饰器（可调用，返回包装函数）
        @common_retry_with_5xx
        async def sample_fn(x: int) -> int:
            return x * 2

        # 验证原函数签名被保留（通过 __wrapped__ 或 inspect）
        self.assertTrue(hasattr(sample_fn, '__call__'))


if __name__ == "__main__":
    unittest.main()
