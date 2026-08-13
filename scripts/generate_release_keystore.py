#!/usr/bin/env python3
# scripts/generate_release_keystore.py
"""
生成 Android release 签名 keystore 与 keystore.properties（私钥不入库）。

跨平台实现（Windows / Linux / macOS），替代原 Windows 专属的 PowerShell 脚本：
  1. 定位 keytool（优先 JAVA_HOME，其次 PATH）
  2. 生成随机密钥库密码（16 位）或使用 --keystore-pass 指定
  3. 调用 keytool 生成 RSA 2048 密钥对，写入 webui-mobile/android/jstart-release.jks
  4. 生成 webui-mobile/android/keystore.properties（build.gradle 读取）

keystore.properties 与 *.jks 均被 .gitignore 忽略，不会进入版本库。
正式分发前请妥善备份 jstart-release.jks 与密码（丢失将无法升级安装）。

用法:
    python scripts/generate_release_keystore.py
    python scripts/generate_release_keystore.py --keystore-pass "MyStrongPass123"
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import string
import subprocess
import sys
from pathlib import Path

KEYSTORE_NAME = "jstart-release.jks"
PROPS_NAME = "keystore.properties"
DNAME = "CN=Jstart Mobile, OU=Jstart, O=Jstart, L=Unknown, ST=Unknown, C=CN"


def find_keytool() -> str:
    """定位 keytool 可执行文件（优先 JAVA_HOME，其次 PATH）。"""
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        keytool_name = "keytool.exe" if sys.platform == "win32" else "keytool"
        candidate = Path(java_home) / "bin" / keytool_name
        if candidate.exists():
            return str(candidate)
    resolved = shutil.which("keytool")
    if resolved:
        return resolved
    raise RuntimeError(
        "未找到 keytool：请安装 JDK 并设置 JAVA_HOME，或将其 bin 目录加入 PATH。"
    )


def generate_password(length: int = 16) -> str:
    """生成加密安全的随机密钥库密码。"""
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def run_keytool(keytool: str, keystore: Path, alias: str, validity: int, password: str) -> None:
    """调用 keytool 生成 RSA 2048 密钥对。"""
    cmd = [
        keytool,
        "-genkeypair",
        "-v",
        "-keystore",
        str(keystore),
        "-alias",
        alias,
        "-keyalg",
        "RSA",
        "-keysize",
        "2048",
        "-validity",
        str(validity),
        "-storepass",
        password,
        "-keypass",
        password,
        "-dname",
        DNAME,
    ]
    result = subprocess.run(cmd, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"keytool 执行失败（exit code {result.returncode}）。")


def write_props(props_file: Path, password: str, alias: str) -> None:
    """写入 keystore.properties（build.gradle 自动读取）。"""
    props_file.write_text(
        "# Release 签名配置 — 由 scripts/generate_release_keystore.py 生成。\n"
        "# 切勿提交到版本库（.gitignore 已忽略）。\n"
        f"storeFile={KEYSTORE_NAME}\n"
        f"storePassword={password}\n"
        f"keyAlias={alias}\n"
        f"keyPassword={password}\n",
        encoding="utf-8",
    )


def parse_args() -> argparse.Namespace:
    """解析命令行参数（keystore 目录、别名、有效期、密码）。"""
    parser = argparse.ArgumentParser(
        description="生成 Android release 签名 keystore（跨平台）"
    )
    parser.add_argument(
        "--keystore-dir",
        default="webui-mobile/android",
        help="输出目录（相对仓库根），默认 webui-mobile/android",
    )
    parser.add_argument(
        "--alias", default="jstart-release", help="密钥别名，默认 jstart-release"
    )
    parser.add_argument(
        "--validity",
        type=int,
        default=10000,
        help="有效天数，默认 10000（约 27 年）",
    )
    parser.add_argument(
        "--keystore-pass",
        default="",
        help="密钥库密码，省略时自动生成随机密码",
    )
    return parser.parse_args()


def main() -> int:
    """生成 release keystore 与 keystore.properties 的主流程。

    Returns:
        0 表示成功，1 表示失败（如 keystore 已存在或 keytool 调用失败）
    """
    args = parse_args()
    repo_root = Path(__file__).resolve().parent.parent
    target_dir = repo_root / args.keystore_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    keystore_file = target_dir / KEYSTORE_NAME
    props_file = target_dir / PROPS_NAME

    if keystore_file.exists():
        print(f"已存在 {keystore_file}，请先备份并手动删除后再生成。", file=sys.stderr)
        return 1

    try:
        keytool = find_keytool()
        password = args.keystore_pass or generate_password()
        print(f"生成 release 签名密钥对（RSA 2048, 有效期 {args.validity} 天）...")
        run_keytool(keytool, keystore_file, args.alias, args.validity, password)
        write_props(props_file, password, args.alias)
    except RuntimeError as e:
        print(f"错误: {e}", file=sys.stderr)
        # 清理半成品，避免下次运行误判已存在
        keystore_file.unlink(missing_ok=True)
        return 1

    print(f"✔ 已生成：{keystore_file}")
    print(f"✔ 已生成：{props_file}（build.gradle 自动读取）")
    print("")
    print("⚠ 请立即备份 jstart-release.jks 与密码（见 keystore.properties），")
    print("  私钥丢失将导致已安装用户无法升级。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
