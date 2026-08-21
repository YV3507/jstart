#!/usr/bin/env python3
# tests/config/test_field_meta_consistency.py
"""
配置字段元数据（FIELD_META）一致性测试。

验证 config/fields/*.py 内联元数据与派生视图
（constants / config_sections）之间的契约：
  - 元数据键必须真实存在于 Settings；
  - section 路径必须指向 CONFIG_SECTIONS 中的真实卡片；
  - 各派生视图与元数据声明双向一致；
  - 跨卡片重复归属（admin_ids / admin_ratelimit_exemption）须保留。

新增配置项时只需在对应 fields 模块补一条 FIELD_META 记录，
本测试防止出现孤儿元数据、失效路径或派生缺失。
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.config_loader import Settings
from config.config_sections import CONFIG_SECTIONS
from config.field_meta import FIELD_LABELS, FIELD_META, FIELD_SECTIONS
from config.field_registry import (
    FIELD_VISIBILITY,
    NUMERIC_LIST_FIELDS,
    RESTART_REQUIRED_FIELDS,
)

_VALID_VISIBILITY = {"read_write", "write_only", "read_only", "hidden"}


def _settings_fields() -> set[str]:
    return {n for n in Settings.model_fields if n != "model_config"}


def _card_paths() -> set[str]:
    return {
        f"{section['key']}/{card['key']}"
        for section in CONFIG_SECTIONS
        for card in section["cards"]
    }


def _fields_of(card_path: str) -> set[str]:
    for section in CONFIG_SECTIONS:
        for card in section["cards"]:
            if f"{section['key']}/{card['key']}" == card_path:
                return set(card["fields"])
    return set()


class TestFieldMetaContract:

    def test_meta_keys_are_settings_fields(self):
        """FIELD_META 的每个键都必须真实存在于 Settings"""
        assert not set(FIELD_META) - _settings_fields()

    def test_section_paths_exist_in_sections(self):
        """FIELD_SECTIONS 的每个 section/card 路径都必须是真实卡片"""
        paths = _card_paths()
        for name, locs in FIELD_SECTIONS.items():
            for loc in locs:
                assert loc in paths, f"{name} 的 section {loc} 不是有效卡片路径"

    def test_card_fields_are_settings_fields(self):
        """卡片中的每个字段都必须真实存在于 Settings"""
        settings = _settings_fields()
        for section in CONFIG_SECTIONS:
            for card in section["cards"]:
                assert not set(card["fields"]) - settings, \
                    f"卡片 {section['key']}/{card['key']} 含无效字段"

    def test_visibility_derived_from_meta(self):
        """FIELD_VISIBILITY 与元数据声明双向一致，且取值合法"""
        declared = {
            name: meta["visibility"]
            for name, meta in FIELD_META.items()
            if meta.get("visibility") not in (None, "read_write")
        }
        assert declared == FIELD_VISIBILITY
        for vis in FIELD_VISIBILITY.values():
            assert vis in _VALID_VISIBILITY

    def test_restart_required_derived_from_meta(self):
        """RESTART_REQUIRED_FIELDS 与元数据声明一致"""
        declared = {
            name for name, meta in FIELD_META.items() if meta.get("restart_required")
        }
        assert declared == RESTART_REQUIRED_FIELDS

    def test_numeric_list_derived_from_meta(self):
        """NUMERIC_LIST_FIELDS 与元数据声明一致"""
        declared = {
            name for name, meta in FIELD_META.items() if meta.get("numeric_list")
        }
        assert declared == NUMERIC_LIST_FIELDS

    def test_labels_derived_from_meta(self):
        """标签覆盖表与元数据声明一致"""
        declared = {
            name: meta["label"] for name, meta in FIELD_META.items() if meta.get("label")
        }
        assert declared == FIELD_LABELS

    def test_every_sectioned_field_appears_in_cards(self):
        """声明了 section 的字段必须出现在对应卡片中"""
        for name, locs in FIELD_SECTIONS.items():
            for loc in locs:
                assert name in _fields_of(loc), f"{name} 未出现在卡片 {loc}"

    def test_duplicate_card_placement_preserved(self):
        """跨卡片重复归属（admin_ids / admin_ratelimit_exemption）须保留"""
        for name in ("admin_ids", "admin_ratelimit_exemption"):
            assert name in _fields_of("access/admin")
            assert name in _fields_of("ratelimit/user_ratelimit")
