# adapters/qqbot/_http.py
"""QQBot 适配器共享的 HTTP 客户端工厂。

httpx 的默认超时是 5 秒（connect/read/write/pool 全 5s），对 OpenAPI 上传
（图文/语音/文件）偏紧，且默认值随 httpx 版本变化——把超时显式写在一处，
避免每个新建客户端的调用点各自漂移。
"""

from __future__ import annotations

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=60.0, pool=10.0)
"""连接 10s、读 30s、写 60s、连接池 10s。"""


def make_client() -> httpx.AsyncClient:
    """创建带显式超时的 HTTP 客户端（调用方负责 close）。"""
    return httpx.AsyncClient(timeout=DEFAULT_TIMEOUT)
