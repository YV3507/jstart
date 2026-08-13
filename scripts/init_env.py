#!/usr/bin/env python3
# scripts/init_env.py
"""
生成并引导填写 .env 配置文件（替代手动 `cp .env.example .env` + 编辑）。

行为：
  1. .env 不存在时，从 .env.example 复制模板生成（不覆盖已存在的 .env，除非 --force）
  2. 检测必填项（ADMIN_IDS / ALLOWED_GROUP_IDS / LLM_API_KEY）是否缺失或仍为模板占位符，
     对未配置项进行交互式询问并写回 .env
  3. 引导选择配置预设（CONFIG_PRESET：minimal / balanced / full，按场景推荐，回车默认 full），
     已显式设置则跳过；也可用 --preset 直接指定
  4. 可选 --check：校验 LLM API Key 连通性（OpenAI 兼容 /models 端点）

用法：
    python scripts/init_env.py                    # 生成（如缺失）并引导填写必填项 + 预设
    python scripts/init_env.py --force            # 强制从模板重新生成 .env（覆盖已有文件）
    python scripts/init_env.py --preset balanced  # 跳过预设交互，直接指定预设
    python scripts/init_env.py --check            # 生成/引导后校验 LLM Key 连通性

仅使用 Python 标准库，可在安装依赖前运行。
"""

import argparse
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / ".env.example"
TARGET = ROOT / ".env"

# 必填项：key -> 提示语
REQUIRED_FIELDS = {
    "ADMIN_IDS": "管理员 QQ 号（多个用英文逗号分隔，如 123456,789012）",
    "ALLOWED_GROUP_IDS": "允许机器人响应的群号（多个用英文逗号分隔，如 987654321；留空则仅私聊）",
    "LLM_API_KEY": "LLM API Key（必填，形如 sk-xxx）",
}

# 配置预设：key -> 说明（与 config/presets/ 保持一致；此处内联以保证仅标准库可运行）
PRESET_CHOICES = {
    "minimal": "仅核心对话，关闭所有可选功能（功能验证 / 最低配，适合 1C1G）",
    "balanced": "保留审核/记忆/Agent/WebUI，关闭联网搜索/图像描述/知识库/重排序（适合 1C2G 或追求更省）",
    "full": "满配置运行全部高级特性（默认，生产验证配置，2C2G+ 可稳定运行）",
}
DEFAULT_PRESET = "full"

# 通用占位值集合（出现在模板行值中即视为未配置）
PLACEHOLDER_VALUES = {"987654321", "sk-your-key-here", "your_api_key", "sk-XXX", "xxx", ""}


def parse_env(text: str) -> dict:
    """解析 .env 文本：返回 {key: (line_index, is_commented, value)}"""
    result = {}
    for i, line in enumerate(text.splitlines()):
        stripped = line.strip()
        if not stripped or (stripped.startswith("#") and "=" not in stripped):
            continue
        is_commented = stripped.startswith("#")
        body = stripped.lstrip("#").strip()
        if "=" not in body:
            continue
        key, _, value = body.partition("=")
        result[key.strip()] = (i, is_commented, value.strip())
    return result


def render_env(lines: list, key: str, value: str) -> list:
    """将 key 的值写为 'KEY=value'（去掉注释前缀），返回新行列表。key 不存在则追加。"""
    prefix = f"{key}="
    for i, line in enumerate(lines):
        stripped = line.strip()
        body = stripped.lstrip("#").strip()
        if body.startswith(prefix) or stripped.startswith(prefix):
            lines[i] = f"{key}={value}\n"
            return lines
    lines.append(f"\n{key}={value}\n")
    return lines


def value_is_placeholder(value: str) -> bool:
    """判断值是否仍是模板占位符（未真实配置）"""
    v = value.strip()
    if not v:
        return True
    if v in PLACEHOLDER_VALUES:
        return True
    # 形如 sk-xxx... / your_xxx 的占位
    lowered = v.lower()
    return v.startswith(("sk-your", "your_")) or "your-key-here" in lowered


def fill_required(target: Path) -> list:
    """检测必填项，返回仍未配置的 key 列表"""
    if not target.exists():
        return list(REQUIRED_FIELDS)
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    parsed = parse_env("".join(lines))
    return [
        key for key in REQUIRED_FIELDS
        if key not in parsed or value_is_placeholder(parsed[key][2])
    ]


def prompt_and_write(target: Path, missing: list) -> None:
    """对缺失项交互询问并写回 .env"""
    if not missing:
        return
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    for key in missing:
        prompt = REQUIRED_FIELDS[key]
        answer = input(f"  请填写 {key}（{prompt}）：").strip()
        if answer:
            lines = render_env(lines, key, answer)
            print(f"    ✓ {key} 已写入")
        else:
            print(f"    - {key} 留空（可稍后编辑 .env 或通过 WebUI 系统配置页面设置）")
    target.write_text("".join(lines), encoding="utf-8")


def write_preset(target: Path, preset: str) -> None:
    """将 CONFIG_PRESET 写入 .env（去掉注释前缀；不存在则追加）"""
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    lines = render_env(lines, "CONFIG_PRESET", preset)
    target.write_text("".join(lines), encoding="utf-8")
    print(f"    ✓ CONFIG_PRESET={preset} 已写入（需重启生效）")


def prompt_preset(target: Path) -> None:
    """引导选择配置预设并写回 .env。

    若 .env 已显式设置（未注释）则跳过；回车默认 full。
    预设只是默认值层：切换后任一字段仍可被 .env 或 WebUI 单独覆盖。
    """
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    parsed = parse_env("".join(lines))
    entry = parsed.get("CONFIG_PRESET")
    if entry and not entry[1] and entry[2].strip().lower() in PRESET_CHOICES:
        print(f"\n已显式设置 CONFIG_PRESET={entry[2].strip()}，跳过预设引导")
        return
    print("\n配置预设（决定功能开合与资源占用，之后可在 WebUI 或 .env 中随时调整）：")
    for name, desc in PRESET_CHOICES.items():
        print(f"  {name:<8} {desc}")
    answer = input(f"  输入预设名（回车默认 {DEFAULT_PRESET}）：").strip().lower()
    if answer not in PRESET_CHOICES:
        print(f"    - 输入无效或留空，保持默认 {DEFAULT_PRESET} 预设")
        return
    write_preset(target, answer)


def check_llm_key(target: Path) -> None:
    """可选：校验 LLM_API_KEY 连通性（OpenAI 兼容 /models 端点）"""
    parsed = parse_env(target.read_text(encoding="utf-8"))
    entry = parsed.get("LLM_API_KEY")
    api_key = entry[2] if entry else ""
    if not api_key or value_is_placeholder(api_key):
        print("[check] LLM_API_KEY 未配置，跳过连通性校验")
        return
    entry_base = parsed.get("LLM_API_BASE")
    base = (entry_base[2] if entry_base else "").strip().rstrip("/") or "https://api.deepseek.com/v1"
    url = f"{base}/models"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                print(f"[check] ✓ LLM API Key 有效（{url} 返回 200）")
            else:
                print(f"[check] ⚠ LLM API 返回状态码 {resp.status}，请检查 Key")
    except urllib.error.HTTPError as e:
        print(f"[check] ✗ LLM API Key 无效（HTTP {e.code}：{e.reason}）")
    except Exception as e:  # 网络校验失败仅提示，不阻断
        print(f"[check] ⚠ 无法连接 LLM API（{e}），请检查网络与 LLM_API_BASE")


def main() -> int:
    """生成 .env（如缺失）并引导填写必填项与配置预设。

    Returns:
        0 表示成功，1 表示失败（如缺少模板文件）
    """
    parser = argparse.ArgumentParser(description="生成并引导填写 .env 配置")
    parser.add_argument("--force", action="store_true", help=".env 已存在时也从模板重新生成")
    parser.add_argument("--check", action="store_true", help="填写后校验 LLM API Key 连通性")
    parser.add_argument("--preset", metavar="NAME", choices=list(PRESET_CHOICES),
                        help="直接指定配置预设（minimal/balanced/full），跳过交互引导")
    args = parser.parse_args()

    if not TEMPLATE.exists():
        print(f"错误：未找到模板文件 {TEMPLATE}（请确认在项目根目录运行）")
        return 1

    if TARGET.exists() and not args.force:
        print(f".env 已存在（{TARGET}），跳过生成。使用 --force 可从模板重新生成。")
    else:
        if TARGET.exists():
            print("--force 已指定，将从模板重新生成 .env（原文件不保留）")
        shutil.copy2(TEMPLATE, TARGET)
        print(f"已从模板生成 {TARGET}")

    missing = fill_required(TARGET)
    if missing:
        print("\n以下必填项尚未配置，请逐项填写（回车可跳过）：")
        prompt_and_write(TARGET, missing)
    else:
        print("\n必填项均已配置。")

    # 配置预设：--preset 显式指定优先，否则交互引导（已显式设置则跳过）
    if args.preset:
        write_preset(TARGET, args.preset)
    else:
        prompt_preset(TARGET)

    if args.check:
        print("\n校验 LLM API Key 连通性：")
        check_llm_key(TARGET)

    print("\n下一步：")
    print("  1. 若尚未启动 OneBot 实现（如 NapCat），请先完成对接（见 docs/quick-start.md）")
    print("  2. 启动机器人：python bot.py")
    print("  3. 其余配置建议通过 WebUI 在线调整（启动后访问 http://<IP>:8080/webui，构建方式见 docs/quick-start.md）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
