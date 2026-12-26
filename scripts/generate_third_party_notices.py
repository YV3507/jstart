#!/usr/bin/env python3
"""Generate third-party notices for Jstart distribution artifacts.

The generated files are intentionally committed:

* ``webui-frontend/public/third-party-licenses.txt`` is copied by Vite into
  ``webui-frontend/dist`` and served with the desktop WebUI.
* ``webui-mobile/public/third-party-licenses.txt`` is copied by Vite and
  Capacitor into the Android APK's ``assets/public`` directory.
* ``webui-mobile/android/app/src/main/assets/third-party-licenses-android.txt``
  covers native/Maven dependencies packaged in the APK.
* ``THIRD_PARTY_NOTICES.md`` is the repository-level inventory and entry point.
* A copy of the project's ``LICENSE`` and ``NOTICE`` is placed in each web
  public directory so the project license and notice ship with every build.

Only production npm dependencies are included. Dev/build dependencies such as
Sharp/libvips or Lightning CSS are not shipped in the web bundle or APK.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT / "scripts" / "third_party_license_templates"
ANDROID_DEPS_PATH = ROOT / "scripts" / "android_third_party_dependencies.json"
ANDROID_NOTICE_PATH = (
    ROOT
    / "webui-mobile"
    / "android"
    / "app"
    / "src"
    / "main"
    / "assets"
    / "third-party-licenses-android.txt"
)
MANIFEST_PATH = ROOT / "THIRD_PARTY_NOTICES.md"

LICENSE_FILE_RE = re.compile(r"^(?:licen[cs]e|notice|copying)", re.IGNORECASE)
LICENSE_TEMPLATE_FILES = {
    "MIT": "MIT.txt",
    "ISC": "ISC.txt",
    "0BSD": "0BSD.txt",
    "BlueOak-1.0.0": "BlueOak-1.0.0.txt",
    "Unlicense": "Unlicense.txt",
    "BSD-2-Clause": "BSD-3-Clause.txt",
    "BSD-3-Clause": "BSD-3-Clause.txt",
}

NPM_TARGETS = (
    {
        "key": "frontend",
        "label": "Desktop WebUI (webui-frontend)",
        "title": "桌面 WebUI（webui-frontend）",
        "lock_path": ROOT / "webui-frontend" / "package-lock.json",
        "output_path": ROOT / "webui-frontend" / "public" / "third-party-licenses.txt",
        "dist_path": "webui-frontend/dist/third-party-licenses.txt",
    },
    {
        "key": "mobile",
        "label": "Mobile WebUI (webui-mobile)",
        "title": "移动端 Web UI（webui-mobile）",
        "lock_path": ROOT / "webui-mobile" / "package-lock.json",
        "output_path": ROOT / "webui-mobile" / "public" / "third-party-licenses.txt",
        "dist_path": "webui-mobile/dist/third-party-licenses.txt",
    },
)
PROJECT_LEGAL_FILES = ("LICENSE", "NOTICE")


def read_text_file(path: Path) -> str:
    """Read a text file as normalized UTF-8 (line endings normalized to LF)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()


def format_author(value: Any) -> str | None:
    """Extract a human-readable copyright holder from package.json author."""
    if isinstance(value, str):
        value = value.strip()
        return value or None
    if isinstance(value, dict):
        name = str(value.get("name") or "").strip()
        email = str(value.get("email") or "").strip()
        if name and email:
            return f"{name} <{email}>"
        return name or email or None
    if isinstance(value, list):
        parts = [format_author(item) for item in value]
        parts = [part for part in parts if part]
        return ", ".join(parts) if parts else None
    return None


def format_repository(value: Any) -> str | None:
    """Normalize package.json repository metadata into a browsable URL."""
    if isinstance(value, dict):
        value = value.get("url")
    if not isinstance(value, str):
        return None
    repo = value.strip()
    if not repo:
        return None
    if repo.startswith("git+"):
        repo = repo[4:]
    ssh_match = re.match(r"git@([^:]+):(.+)", repo)
    if ssh_match:
        repo = f"https://{ssh_match.group(1)}/{ssh_match.group(2)}"
    if repo.startswith("git://"):
        repo = "https://" + repo[len("git://") :]
    if repo.endswith(".git"):
        repo = repo[:-4]
    return repo


def fallback_license_ids(expression: str) -> list[str]:
    """Choose license text(s) for a package that ships no license file."""
    expr = expression.strip()
    if " OR " in expr:
        for part in expr.split(" OR "):
            candidate = part.strip(" ()")
            if candidate == "Apache-2.0" or candidate in LICENSE_TEMPLATE_FILES:
                return [candidate]
        raise ValueError(f"没有可用的许可证文本模板: {expression}")
    if " AND " in expr:
        return [part.strip(" ()") for part in expr.split(" AND ")]
    return [expr.strip(" ()")]


def fill_license_template(license_id: str, holder: str) -> str:
    """Return a standard license text with the package's copyright holder."""
    if license_id == "Apache-2.0":
        return f"Copyright (c) {holder}\n\n{read_text_file(ROOT / 'LICENSE')}"
    filename = LICENSE_TEMPLATE_FILES.get(license_id)
    if not filename:
        raise ValueError(f"缺少许可证文本模板: {license_id}")
    text = read_text_file(TEMPLATE_DIR / filename)
    if license_id == "MIT":
        return text.replace(
            "Copyright (c) <year> <copyright holders>",
            f"Copyright (c) {holder}",
        )
    if license_id == "ISC":
        return re.sub(
            r"Copyright <year> <owner>\s*",
            f"Copyright (c) {holder}",
            text,
            count=1,
        )
    if license_id == "0BSD":
        return text.replace(
            "Copyright (C) YEAR by AUTHOR EMAIL",
            f"Copyright (c) {holder}",
        )
    if license_id in {"BSD-2-Clause", "BSD-3-Clause"}:
        return re.sub(
            r"Copyright \(c\) <year> <owner>\.?",
            f"Copyright (c) {holder}.",
            text,
            count=1,
        )
    return f"Copyright (c) {holder}\n\n{text}"


def load_npm_entries(lock_path: Path) -> list[dict[str, Any]]:
    """Collect production packages from a package-lock file and their texts."""
    base = lock_path.parent
    lock = json.loads(read_text_file(lock_path))
    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for rel_path, meta in lock.get("packages", {}).items():
        if not rel_path or meta.get("dev") or meta.get("link"):
            continue
        pkg_dir = base / rel_path
        pkg_json_path = pkg_dir / "package.json"
        if not pkg_json_path.is_file():
            raise FileNotFoundError(
                f"找不到已安装的依赖 {pkg_dir}，请先在 {base.name} 目录执行 npm ci"
            )
        pkg = json.loads(read_text_file(pkg_json_path))
        name = str(pkg.get("name") or meta.get("name") or rel_path.split("node_modules/")[-1])
        version = str(pkg.get("version") or meta.get("version") or "")
        key = (name, version)
        if key in seen:
            continue
        seen.add(key)

        license_expr = pkg.get("license") or meta.get("license") or ""
        if isinstance(license_expr, dict):
            license_expr = license_expr.get("type") or ""
        license_expr = str(license_expr).strip()
        if not license_expr:
            raise ValueError(f"依赖 {name}@{version} 缺少 license 元数据")

        holder = format_author(pkg.get("author")) or f"the {name} contributors"
        license_blocks: list[tuple[str, str]] = []
        for candidate in sorted(pkg_dir.iterdir()):
            if candidate.is_file() and LICENSE_FILE_RE.match(candidate.name):
                text = read_text_file(candidate)
                if text:
                    license_blocks.append((candidate.name, text))

        if license_blocks:
            source = "Bundled license files: " + ", ".join(name for name, _ in license_blocks)
            texts = [f"--- {name} ---\n{text}" for name, text in license_blocks]
        else:
            ids = fallback_license_ids(license_expr)
            source = (
                "Standard license text (the package did not include a license file): "
                + license_expr
            )
            texts = [fill_license_template(lid, holder) for lid in ids]

        entries.append(
            {
                "name": name,
                "version": version,
                "license": license_expr,
                "repository": format_repository(pkg.get("repository")),
                "source": source,
                "texts": texts,
            }
        )

    entries.sort(key=lambda item: (item["name"].lower(), item["version"]))
    return entries


def render_npm_notice(target: dict[str, Any], entries: list[dict[str, Any]]) -> str:
    """Render the complete license bundle copied into one web artifact."""
    lines = [
        "Jstart Third-Party Software Notices",
        "=" * 80,
        f"Artifact: {target['label']}",
        "Generated by scripts/generate_third_party_notices.py. Do not edit manually.",
        f"Source: {target['lock_path'].relative_to(ROOT).as_posix()}",
        "Only production npm dependencies (including transitive dependencies) are listed.",
        f"Package count: {len(entries)}",
        "",
    ]
    for index, entry in enumerate(entries, 1):
        lines.extend(
            [
                "=" * 80,
                f"[{index}] Package: {entry['name']}",
                f"Version: {entry['version']}",
                f"License: {entry['license']}",
            ]
        )
        if entry["repository"]:
            lines.append(f"Repository: {entry['repository']}")
        lines.extend([f"License text source: {entry['source']}", "-" * 80])
        lines.append("\n\n".join(entry["texts"]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def load_android_artifacts() -> list[dict[str, Any]]:
    """Load the committed Maven dependency inventory for the Android APK."""
    if not ANDROID_DEPS_PATH.is_file():
        raise FileNotFoundError(
            f"缺少 {ANDROID_DEPS_PATH.relative_to(ROOT)}，请先运行 "
            "scripts/refresh_android_third_party_dependencies.py"
        )
    data = json.loads(read_text_file(ANDROID_DEPS_PATH))
    artifacts = data.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError(f"{ANDROID_DEPS_PATH} 缺少 artifacts 数组")
    return artifacts


def render_android_notice(artifacts: list[dict[str, Any]]) -> str:
    """Render notices for Maven libraries packaged in the Android APK."""
    lines = [
        "Jstart Third-Party Software Notices - Android Native Libraries",
        "=" * 80,
        "Generated by scripts/generate_third_party_notices.py. Do not edit manually.",
        "Source: scripts/android_third_party_dependencies.json",
        "Configuration: releaseRuntimeClasspath of webui-mobile/android :app",
        f"Artifact count: {len(artifacts)}",
        "",
    ]
    for index, artifact in enumerate(artifacts, 1):
        extra = ""
        if artifact.get("extra_notices"):
            extra = "; " + ", ".join(artifact["extra_notices"])
        lines.extend(
            [
                "-" * 80,
                f"[{index}] Package: {artifact['coordinate']}",
                f"License: {', '.join(artifact['license_ids'])}{extra}",
            ]
        )
        if artifact.get("license_names"):
            lines.append("POM license declarations: " + "; ".join(artifact["license_names"]))

    lines.extend(["", "=" * 80, "License texts", "=" * 80])
    license_ids = {lid for artifact in artifacts for lid in artifact["license_ids"]}
    if "Apache-2.0" in license_ids:
        lines.extend(
            [
                "",
                "Apache License, Version 2.0",
                "-" * 80,
                read_text_file(ROOT / "LICENSE"),
            ]
        )
    for artifact in artifacts:
        if "libyuv" in artifact.get("extra_notices", []):
            lines.extend(
                [
                    "",
                    "libyuv - BSD 3-Clause License",
                    "(embedded in androidx.camera:camera-core)",
                    "-" * 80,
                    read_text_file(TEMPLATE_DIR / "libyuv-BSD-3-Clause.txt"),
                ]
            )
            break
    other_bsd = [
        artifact["coordinate"]
        for artifact in artifacts
        if "BSD-3-Clause" in artifact["license_ids"]
        and "libyuv" not in artifact.get("extra_notices", [])
    ]
    if other_bsd:
        lines.extend(
            [
                "",
                "BSD 3-Clause License (other components)",
                "Components: " + ", ".join(other_bsd),
                "-" * 80,
                fill_license_template("BSD-3-Clause", "the package contributors"),
            ]
        )
    unsupported = license_ids - {"Apache-2.0", "BSD-3-Clause"}
    if unsupported:
        raise ValueError(f"Android 原生依赖出现尚未处理的许可证: {sorted(unsupported)}")
    return "\n".join(lines).rstrip() + "\n"


def markdown_cell(value: Any) -> str:
    """Escape a value for a Markdown table cell."""
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def render_manifest(
    npm_data: list[tuple[dict[str, Any], list[dict[str, Any]]]],
    android_artifacts: list[dict[str, Any]],
) -> str:
    """Render the top-level human-readable inventory."""
    lines = [
        "# 第三方软件与许可声明",
        "",
        "本文件由 `scripts/generate_third_party_notices.py` 自动生成，请勿手工编辑。",
        "Jstart 自有代码、文档和品牌素材按仓库根目录 [LICENSE](LICENSE) 的 Apache License 2.0 授权；",
        "第三方组件的完整许可文本随对应的 Web 构建产物和 Android 包一起分发。",
        "",
        "## 分发位置",
        "",
        "| 分发范围 | 完整许可文本 | 组件数 |",
        "|---|---|---:|",
    ]
    for target, entries in npm_data:
        rel = target["output_path"].relative_to(ROOT).as_posix()
        lines.append(f"| {target['title']} | [{rel}]({rel}) | {len(entries)} |")
    android_rel = ANDROID_NOTICE_PATH.relative_to(ROOT).as_posix()
    lines.append(
        f"| Android 原生库 | [{android_rel}]({android_rel}) | {len(android_artifacts)} |"
    )
    lines.extend(
        [
            "",
            "构建后，桌面端文件位于 `webui-frontend/dist/third-party-licenses.txt`；移动端 Web 文件位于 Android APK 的 `assets/public/third-party-licenses.txt`；Android 原生文件位于 `assets/third-party-licenses-android.txt`。",
            "两个 Web 构建还会包含根目录 `LICENSE` 与 `NOTICE` 的副本。",
            "",
        ]
    )

    for target, entries in npm_data:
        lines.extend(
            [
                f"## {target['title']}（{len(entries)} 个）",
                "",
                "| 组件 | 版本 | 许可证 |",
                "|---|---|---|",
            ]
        )
        for entry in entries:
            lines.append(
                f"| {markdown_cell(entry['name'])} | {markdown_cell(entry['version'])} | {markdown_cell(entry['license'])} |"
            )
        lines.append("")

    lines.extend(
        [
            f"## Android 原生依赖（{len(android_artifacts)} 个）",
            "",
            "| Maven 坐标 | 版本 | 许可证 |",
            "|---|---|---|",
        ]
    )
    for artifact in android_artifacts:
        license_ids = list(artifact["license_ids"])
        if "libyuv" in artifact.get("extra_notices", []):
            license_ids.append("libyuv")
        lines.append(
            f"| {markdown_cell(artifact['coordinate'].rsplit(':', 1)[0])} | {markdown_cell(artifact['version'])} | {markdown_cell(', '.join(license_ids))} |"
        )
    lines.extend(
        [
            "",
            "## 项目自有素材",
            "",
            "以下 Jstart 品牌与界面素材按项目 Apache-2.0 许可随仓库分发（仓库历史中未记录第三方来源）：",
            "",
            "- `webui-frontend/public/For_Login.png`、`webui-frontend/public/favicon.svg`",
            "- `webui-mobile/public/For_Login.png`、`webui-mobile/public/favicon.svg`、`webui-mobile/public/icons.svg`",
            "- Android `res/` 中由 `For_Login.png` 生成的应用图标与启动屏资源",
            "",
            "如果后续引入外部图片、图标、字体或商标素材，请在本节登记来源和许可，并随构建产物分发相应声明。",
            "",
            "## 构建工具与未打包的依赖",
            "",
            "- `webui-mobile/android/gradle/wrapper/gradle-wrapper.jar` 为 Gradle Wrapper，内部包含上游 `META-INF/LICENSE`；`gradlew` 和 `gradlew.bat` 保留原有的版权与 SPDX 许可声明。",
            "- Vite、TypeScript、Sharp/libvips（LGPL）与 Lightning CSS（MPL-2.0）等开发/构建依赖不进入前端运行时 bundle 或 APK。若对外分发 `node_modules` 或整个构建环境，需要另行遵守其许可，包括相应的声明与源码提供义务。",
            "",
            "## Python 依赖",
            "",
            "Python 依赖不随仓库、前端构建产物或 APK 直接打包；它们由 `pip`/`uv` 按各自许可证安装，`uv.lock` 仅用于锁定版本。",
            "",
            "## 重新生成",
            "",
            "依赖或 Android 版本变化后执行：",
            "",
            "```bash",
            "cd webui-frontend",
            "npm ci",
            "cd ../webui-mobile",
            "npm ci",
            "cd ..",
            "# Android 原生依赖变化时（需要 JDK 21、Android SDK 和 Gradle 缓存）",
            "python scripts/refresh_android_third_party_dependencies.py",
            "python scripts/generate_third_party_notices.py",
            "# 重新生成需要提交的 Web 构建产物",
            "cd webui-frontend",
            "npm run build",
            "cd ../webui-mobile",
            "npm run build",
            "npx cap sync android",
            "```",
            "",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="只检查生成文件是否最新，不写入文件",
    )
    args = parser.parse_args()

    outputs: dict[Path, str] = {}
    npm_data: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for target in NPM_TARGETS:
        entries = load_npm_entries(target["lock_path"])
        npm_data.append((target, entries))
        outputs[target["output_path"]] = render_npm_notice(target, entries)
        for doc_name in PROJECT_LEGAL_FILES:
            outputs[target["output_path"].parent / doc_name] = (ROOT / doc_name).read_text(
                encoding="utf-8"
            )

    android_artifacts = load_android_artifacts()
    outputs[ANDROID_NOTICE_PATH] = render_android_notice(android_artifacts)
    outputs[MANIFEST_PATH] = render_manifest(npm_data, android_artifacts)

    stale = []
    for path, content in outputs.items():
        if args.check:
            current = path.read_text(encoding="utf-8") if path.is_file() else None
            if current != content:
                stale.append(path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8"))
            print(f"wrote {path.relative_to(ROOT).as_posix()} ({len(content.encode('utf-8'))} bytes)")

    if args.check:
        if stale:
            print("Third-party notice files are out of date:")
            for path in stale:
                print(f"  {path.relative_to(ROOT).as_posix()}")
            return 1
        print("Third-party notice files are up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
