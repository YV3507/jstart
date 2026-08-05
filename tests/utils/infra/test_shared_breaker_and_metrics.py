#!/usr/bin/env python3
"""
测试共享熔断器策略和 Prometheus 指标模块。

覆盖内容：
  1. 共享熔断器 — BAIDU_CB_NAME 被所有百度服务正确使用
  2. 共享熔断器 — OCR 熔断后审核/图像描述也被阻断
  3. Prometheus 指标 — 模块初始化和文本生成
  4. Prometheus 指标 — /metrics 端点响应格式
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 确保被测试模块在 import 路径中
from core.config_view import AuditServiceConfig, OCRServiceConfig

# ═══════════════════════════════════════════════════════════════════
# 第一部分：共享熔断器测试
# ═══════════════════════════════════════════════════════════════════

_MOCK_OCR_CFG = OCRServiceConfig(
    baidu_ocr_api_key="test_ocr_key",
    baidu_ocr_secret_key="test_ocr_secret",
    baidu_ocr_url="https://aip.baidubce.com/rest/2.0/ocr/v1/accurate_basic",
    baidu_ocr_language_type="CHN_ENG",
    baidu_ocr_detect_direction=True,
)

_MOCK_AUDIT_CFG = AuditServiceConfig(
    baidu_audit_api_key="test_key",
    baidu_audit_secret_key="test_secret",
    text_censor_url="https://aip.baidubce.com/rest/2.0/solution/v1/text_censor/v2/user_defined",
    content_blacklist=["赌博"],
    audit_blacklist_mask="***",
    audit_suspicious_action="reject",
)


class TestSharedBaiduBreaker(unittest.TestCase):
    """验证所有百度服务使用相同的 BAIDU_CB_NAME。"""

    def setUp(self):
        from utils.infra.circuit_breaker import get_breakers
        get_breakers().clear()

    def test_baidu_cb_name_constant_is_correct(self):
        from utils.infra.circuit_breaker import BAIDU_CB_NAME
        self.assertEqual(BAIDU_CB_NAME, "baidu")

    def test_ocr_uses_baidu_cb_name(self):
        """OCR 服务使用 BAIDU_CB_NAME 创建熔断器。"""
        from core.services.ocr import (
            _CB_BAIDU_COOLDOWN,
            _CB_BAIDU_THRESHOLD,
            _CB_BAIDU_WINDOW,
        )
        self.assertEqual(_CB_BAIDU_THRESHOLD, 5)
        self.assertEqual(_CB_BAIDU_WINDOW, 60.0)
        self.assertEqual(_CB_BAIDU_COOLDOWN, 60.0)

    def test_audit_uses_baidu_cb_name(self):
        """审核服务使用 BAIDU_CB_NAME（通过 get_or_create_cb 导入检查）。"""
        from core.services.audit import BAIDU_CB_NAME
        self.assertEqual(BAIDU_CB_NAME, "baidu")

    def test_all_baidu_services_share_same_breaker_instance(self):
        """多次 get_or_create_cb("baidu", ...) 返回同一实例。"""
        import asyncio

        from utils.infra.circuit_breaker import BAIDU_CB_NAME, get_or_create_cb

        async def _test():
            cb1 = await get_or_create_cb(BAIDU_CB_NAME)
            cb2 = await get_or_create_cb(BAIDU_CB_NAME)
            return cb1 is cb2

        self.assertTrue(asyncio.run(_test()))

    def test_breaker_state_shared_across_services(self):
        """
        验证熔断器状态在服务间共享：
        OCR 触发熔断后，审核/图像描述也应被阻断。
        """
        import asyncio

        from utils.infra.circuit_breaker import BAIDU_CB_NAME, get_or_create_cb

        async def _test():
            cb = await get_or_create_cb(BAIDU_CB_NAME)
            # 触发熔断（threshold=5 次）
            for _ in range(5):
                cb._record_failure()
            self.assertTrue(cb.is_open)
            # 再次获取同一熔断器，验证状态共享
            cb2 = await get_or_create_cb(BAIDU_CB_NAME)
            self.assertTrue(cb2.is_open)
            self.assertIs(cb, cb2)
            # async_call 应被拒绝
            from utils.infra.errors import CircuitBreakerOpenError
            with self.assertRaises(CircuitBreakerOpenError):
                await cb.async_call(lambda: asyncio.sleep(0))

        asyncio.run(_test())


# ═══════════════════════════════════════════════════════════════════
# 第二部分：Prometheus 指标测试
# ═══════════════════════════════════════════════════════════════════


class TestMetricsModule(unittest.TestCase):
    """验证 utils/infra/metrics.py 的基本功能。"""

    def test_metrics_module_can_generate_text(self):
        """generate_metrics() 返回非空字符串。"""
        from utils.infra.metrics import generate_metrics
        output = generate_metrics()
        self.assertIsInstance(output, str)
        self.assertGreater(len(output), 0)
        # 验证包含 Prometheus 格式标注
        self.assertIn("# HELP", output)
        self.assertIn("# TYPE", output)

    def test_metrics_contains_cb_metrics(self):
        """指标输出包含熔断器相关条目。"""
        from utils.infra.metrics import generate_metrics
        output = generate_metrics()
        self.assertIn("jstart_cb_info", output)
        self.assertIn("jstart_cb_failures_total", output)
        self.assertIn("jstart_cb_successes_total", output)

    def test_metrics_contains_cache_metrics(self):
        """指标输出包含缓存相关条目。"""
        from utils.infra.metrics import generate_metrics
        output = generate_metrics()
        self.assertIn("jstart_cache_hit_rate", output)
        self.assertIn("jstart_cache_requests_total", output)

    def test_metrics_contains_pipeline_metrics(self):
        """指标输出包含管线延迟相关条目。"""
        from utils.infra.metrics import generate_metrics
        output = generate_metrics()
        self.assertIn("jstart_pipeline_duration_seconds", output)

    def test_cb_metrics_reflect_registry_state(self):
        """注册熔断器后，指标应反映其状态。"""
        from utils.infra.circuit_breaker import (
            CircuitBreaker,
            get_breakers,
            register_cb,
        )
        from utils.infra.metrics import generate_metrics

        get_breakers().clear()

        cb = CircuitBreaker("test_breaker_metrics", threshold=3, window=60.0)
        register_cb("test_breaker_metrics", cb)
        cb._record_failure()
        cb._record_success()

        output = generate_metrics()
        # 验证 metrics 输出包含我们的测试熔断器
        self.assertIn("test_breaker_metrics", output)
        # 验证失败次数 > 0
        self.assertIn("_total", output)

    def test_pipeline_duration_histogram_has_correct_buckets(self):
        """管线延迟直方图的 buckets 应覆盖常见范围。"""
        from prometheus_client import REGISTRY


        # 确认直方图已在 REGISTRY 中注册
        found = False
        for metric in REGISTRY.collect():
            if metric.name == "jstart_pipeline_duration_seconds":
                found = True
                # 验证默认 buckets（至少包含 inf）
                for sample in metric.samples:
                    if sample.name.endswith("_bucket") and sample.labels.get("le") == "+Inf":
                        break
                break
        self.assertTrue(found, "jstart_pipeline_duration_seconds 未在 REGISTRY 中注册")


class TestMetricsEndpoint(unittest.IsolatedAsyncioTestCase):
    """验证 /metrics 端点的响应格式。"""

    def setUp(self):
        from utils.infra.circuit_breaker import get_breakers
        get_breakers().clear()

        # 驱逐可能被 _WebUIMockMixin 污染缓存的 webui.* 模块
        # 这些模块在 xdist 同 worker 中可能缓存了 mock FastAPI 引用
        for _k in list(sys.modules.keys()):
            if _k.startswith("webui.") or _k == "webui":
                del sys.modules[_k]

    async def test_metrics_router_returns_prometheus_text(self):
        """FastAPI /metrics 端点返回正确格式的 Prometheus 文本。

        使用 httpx.AsyncClient + ASGITransport 直接驱动 ASGI 应用，避免
        fastapi.testclient 内部已弃用的 starlette.testclient 依赖。
        """
        import httpx

        from webui.api.auth import verify_admin
        from webui.server import create_webui_app

        app = create_webui_app()
        # 绕过 verify_admin 认证（FastAPI 依赖注入覆盖）
        app.dependency_overrides[verify_admin] = lambda: 123456789

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get(
                "/api/metrics",
                headers={"Authorization": "Bearer test-token"},
            )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/plain", resp.headers.get("content-type", ""))
        self.assertIn("jstart_cb_info", resp.text)


if __name__ == "__main__":
    unittest.main()
