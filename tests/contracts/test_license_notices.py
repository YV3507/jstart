#!/usr/bin/env python3
"""Regression tests for shipped third-party license notices."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
NPM_NOTICE_TARGETS = (
    (
        "webui-frontend/package-lock.json",
        "webui-frontend/public/third-party-licenses.txt",
    ),
    (
        "webui-mobile/package-lock.json",
        "webui-mobile/public/third-party-licenses.txt",
    ),
)
PROJECT_LEGAL_FILES = (
    "webui-frontend/public/LICENSE",
    "webui-frontend/public/NOTICE",
    "webui-mobile/public/LICENSE",
    "webui-mobile/public/NOTICE",
)


def _package_headers(notice: str) -> set[tuple[str, str]]:
    return set(
        re.findall(
            r"^\[\d+\] Package: (.+)\nVersion: (.+)$",
            notice,
            flags=re.MULTILINE,
        )
    )


class TestThirdPartyNotices(unittest.TestCase):
    def test_npm_notices_cover_all_production_dependencies(self) -> None:
        for lock_rel, notice_rel in NPM_NOTICE_TARGETS:
            lock = json.loads((PROJECT_ROOT / lock_rel).read_text(encoding="utf-8"))
            notice = (PROJECT_ROOT / notice_rel).read_text(encoding="utf-8")
            headers = _package_headers(notice)

            for rel_path, meta in lock.get("packages", {}).items():
                if not rel_path or meta.get("dev") or meta.get("link"):
                    continue
                name = meta.get("name") or rel_path.rsplit("node_modules/", 1)[-1]
                version = str(meta.get("version") or "")
                self.assertIn(
                    (name, version),
                    headers,
                    f"{name}@{version} 未出现在 {notice_rel}，请重新生成第三方许可清单",
                )

    def test_android_notice_covers_resolved_inventory(self) -> None:
        inventory = json.loads(
            (PROJECT_ROOT / "scripts/android_third_party_dependencies.json").read_text(
                encoding="utf-8"
            )
        )
        notice = (
            PROJECT_ROOT
            / "webui-mobile/android/app/src/main/assets/third-party-licenses-android.txt"
        ).read_text(encoding="utf-8")
        for artifact in inventory["artifacts"]:
            self.assertIn(
                f"Package: {artifact['coordinate']}\n",
                notice,
                f"{artifact['coordinate']} 未出现在 Android 原生许可文件中",
            )

    def test_web_public_legal_copies_match_repository_files(self) -> None:
        for name in ("LICENSE", "NOTICE"):
            expected = (PROJECT_ROOT / name).read_bytes().replace(b"\r\n", b"\n")
            for rel in PROJECT_LEGAL_FILES:
                if not rel.endswith("/" + name):
                    continue
                actual = (PROJECT_ROOT / rel).read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(
                    actual,
                    expected,
                    f"{rel} 与仓库根目录 {name} 不一致，请重新生成许可文件",
                )


if __name__ == "__main__":
    unittest.main()
