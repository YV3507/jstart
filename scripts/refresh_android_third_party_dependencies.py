#!/usr/bin/env python3
"""Refresh the resolved Android Maven dependency inventory.

This helper runs Gradle's ``releaseRuntimeClasspath`` dependency report and
reads license metadata from the cached POM files. The resulting JSON is used
by ``scripts/generate_third_party_notices.py`` to build the APK notice file.

Requires JDK 21, an Android SDK, and a warm Gradle cache. By default Gradle runs
offline; pass ``--online`` if a dependency needs to be fetched first.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ANDROID_DIR = ROOT / "webui-mobile" / "android"
OUTPUT = ROOT / "scripts" / "android_third_party_dependencies.json"

COORD_RE = re.compile(
    r"([A-Za-z0-9_.\-]+):([A-Za-z0-9_.\-]+):([^ ()\s]+)(?: -> ([^ ()\s]+))?"
)
NO_LICENSE_FALLBACKS = {
    # POMs below do not declare <licenses>, but these components are Apache-2.0.
    "com.google.auto.value:auto-value-annotations": ["Apache-2.0"],
    "com.google.guava:listenablefuture": ["Apache-2.0"],
    "com.google.zxing:core": ["Apache-2.0"],
}


def gradle_cache_dir() -> Path:
    """Locate the Gradle module cache."""
    gradle_user_home = os.environ.get("GRADLE_USER_HOME")
    base = Path(gradle_user_home).expanduser() if gradle_user_home else Path.home() / ".gradle"
    return base / "caches" / "modules-2" / "files-2.1"


def version_key(version: str) -> tuple[Any, ...]:
    """Sort dotted versions numerically where possible."""
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"([0-9]+)", version)
        if part
    )


def run_dependencies(online: bool) -> str:
    """Run Gradle's dependency report and return stdout."""
    gradlew = ANDROID_DIR / ("gradlew.bat" if os.name == "nt" else "gradlew")
    if not gradlew.exists():
        raise FileNotFoundError(f"找不到 Gradle Wrapper: {gradlew}")
    cmd = [
        str(gradlew),
        ":app:dependencies",
        "--configuration",
        "releaseRuntimeClasspath",
        "--no-daemon",
    ]
    if not online:
        cmd.append("--offline")
    if os.name == "nt":
        cmd = ["cmd", "/c", *cmd]
    print("running:", " ".join(cmd))
    proc = subprocess.run(
        cmd,
        cwd=ANDROID_DIR,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    if proc.returncode != 0:
        print(proc.stderr[-4000:], file=sys.stderr)
        print(proc.stdout[-4000:], file=sys.stderr)
        raise RuntimeError(f"Gradle 依赖报告失败（exit {proc.returncode}）")
    return proc.stdout


def resolve_coordinates(report: str) -> list[tuple[str, str, str]]:
    """Extract Maven coordinates, using Gradle's resolved (RHS) versions."""
    versions: dict[str, set[str]] = defaultdict(set)
    for line in report.splitlines():
        for match in COORD_RE.finditer(line):
            group, artifact, requested, resolved = match.groups()
            if requested.startswith("$") or artifact.endswith("-bom"):
                continue
            versions[f"{group}:{artifact}"].add(resolved or requested)
    return [
        (f"{ga}:{max(vs, key=version_key)}", ga, max(vs, key=version_key))
        for ga, vs in sorted(versions.items())
    ]


def find_pom(cache: Path, group: str, artifact: str, version: str) -> Path:
    """Find a cached POM for a resolved Maven coordinate."""
    base = cache / group / artifact / version
    poms = sorted(base.glob("*/*.pom")) if base.is_dir() else []
    if not poms:
        raise FileNotFoundError(
            f"Gradle 缓存中缺少 {group}:{artifact}:{version} 的 POM，请先在线构建一次以填充缓存"
        )
    return poms[0]


def read_pom_licenses(pom: Path) -> tuple[list[str], list[str]]:
    """Read license names and URLs from a Maven POM."""
    root = ET.parse(pom).getroot()
    ns = {"m": "http://maven.apache.org/POM/4.0.0"}
    names: list[str] = []
    urls: list[str] = []
    for license_el in root.findall(".//m:licenses/m:license", ns):
        name = (license_el.findtext("m:name", default="", namespaces=ns) or "").strip()
        url = (license_el.findtext("m:url", default="", namespaces=ns) or "").strip()
        if name or url:
            names.append(name or url)
            urls.append(url)
    return names, urls


def map_license_ids(ga: str, names: list[str]) -> list[str]:
    """Map POM license names to SPDX identifiers used by the notice generator."""
    ids: set[str] = set()
    for name in names:
        lower = name.lower()
        if "apache" in lower:
            ids.add("Apache-2.0")
        if "bsd" in lower:
            ids.add("BSD-3-Clause")
    if not ids:
        ids.update(NO_LICENSE_FALLBACKS.get(ga, []))
    if not ids:
        raise ValueError(f"无法识别 {ga} 的许可证，请补充 POM 或 NO_LICENSE_FALLBACKS：{names}")
    return sorted(ids)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="允许 Gradle 联网解析依赖")
    args = parser.parse_args()

    report = run_dependencies(args.online)
    cache = gradle_cache_dir()
    artifacts: list[dict[str, Any]] = []
    for coordinate, ga, version in resolve_coordinates(report):
        group, artifact = ga.split(":", 1)
        names, urls = read_pom_licenses(find_pom(cache, group, artifact, version))
        license_ids = map_license_ids(ga, names)
        entry: dict[str, Any] = {
            "coordinate": coordinate,
            "version": version,
            "license_ids": license_ids,
            "license_names": names,
            "license_urls": urls,
        }
        # camera-core bundles libyuv (BSD-3-Clause); its POM points at libyuv's
        # README.chromium rather than a standalone license artifact.
        if ga == "androidx.camera:camera-core" and "BSD-3-Clause" in license_ids:
            entry["extra_notices"] = ["libyuv"]
        artifacts.append(entry)

    artifacts.sort(key=lambda item: item["coordinate"])
    payload = {
        "generated_by": "scripts/refresh_android_third_party_dependencies.py",
        "configuration": "webui-mobile/android :app releaseRuntimeClasspath",
        "artifact_count": len(artifacts),
        "artifacts": artifacts,
    }
    OUTPUT.write_bytes((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"wrote {OUTPUT.relative_to(ROOT).as_posix()} ({len(artifacts)} artifacts)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
