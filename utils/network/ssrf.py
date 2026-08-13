"""
SSRF 防护工具：校验 URL 目标必须解析到公网地址。

从 core/tools/fetch_url.py 下沉的公共模块，供 fetch_url 工具、
媒体下载（utils/media/media.py）等所有发起外联请求的模块复用。

用法：
    block_reason = await asyncio.to_thread(assert_public_url, url)
    if block_reason:
        ...  # 拒绝访问
"""

import ipaddress
import socket
from urllib.parse import urlparse


def _is_restricted_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """内网/回环/链路本地（含云元数据 169.254.169.254）/保留/组播/未指定地址均不可访问。"""
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def assert_public_url(url: str) -> str | None:
    """SSRF 防护：校验 URL 目标必须解析到公网地址。

    返回 None 表示允许访问；否则返回错误描述文本。
    域名解析后检查所有结果，任一命中内网/保留段即拒绝，
    防止 prompt injection 诱导 Agent 访问内网服务/云元数据接口。
    """
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        if not host:
            return "URL 缺少有效的主机名。"
        try:
            addr = ipaddress.ip_address(host)
        except ValueError:
            try:
                infos = socket.getaddrinfo(host, None)
            except OSError:
                return f"无法解析主机名: {host}"
            for info in infos:
                try:
                    ip = ipaddress.ip_address(info[4][0])
                except ValueError:
                    continue
                if _is_restricted_ip(ip):
                    return f"目标 {host} 解析到内网/保留地址（{info[4][0]}），已拒绝访问"
            return None
        else:
            if _is_restricted_ip(addr):
                return f"目标地址 {host} 为内网/保留地址，已拒绝访问"
            return None
    except Exception as e:
        return f"URL 安全校验失败: {e}"
