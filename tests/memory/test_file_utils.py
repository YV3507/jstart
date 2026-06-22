#!/usr/bin/env python3
# tests/memory/test_file_utils.py
"""
文件记忆通用工具函数测试
"""  

import pytest
from memory.file_utils import (
    has_cjk,
    expand_query,
    cjk_relevance_boost,
    guess_importance,
    extract_facts,
)


class TestHasCjk:
    def test_cjk_text_returns_true(self):
        assert has_cjk("你好世界") is True
        assert has_cjk("Hello 你好") is True
        assert has_cjk("中文汉字测试") is True

    def test_ascii_text_returns_false(self):
        assert has_cjk("hello world") is False
        assert has_cjk("12345") is False

    def test_empty_string(self):
        assert has_cjk("") is False

    def test_mixed_text(self):
        assert has_cjk("abc日本語def") is True


class TestExpandQuery:
    def test_disabled_returns_original(self):
        assert expand_query("你好世界", enabled=False) == "你好世界"

    def test_ascii_query_returns_original(self):
        assert expand_query("hello world", enabled=True) == "hello world"

    def test_empty_query(self):
        assert expand_query("", enabled=True) == ""

    def test_short_cjk_words_ignored(self):
        """单字或短词不被扩展"""
        result = expand_query("的", enabled=True)
        assert result == "的"


class TestCjkRelevanceBoost:
    def test_empty_query_returns_zero(self):
        assert cjk_relevance_boost("", "content") == 0.0

    def test_empty_content_returns_zero(self):
        assert cjk_relevance_boost("你好", "") == 0.0

    def test_no_cjk_in_query_returns_zero(self):
        assert cjk_relevance_boost("hello", "Hello world") == 0.0

    def test_full_overlap(self):
        score = cjk_relevance_boost("你好", "你好世界")
        assert score == pytest.approx(0.3)

    def test_partial_overlap(self):
        score = cjk_relevance_boost("你好世界", "世界和平")
        assert score == pytest.approx(0.15)  # 2/4 * 0.3

    def test_no_overlap(self):
        score = cjk_relevance_boost("你好", "再见")
        assert score == 0.0


class TestGuessImportance:
    def test_non_user_role_returns_zero(self):
        assert guess_importance("我叫小明", role="assistant") == 0.0

    def test_empty_content_returns_zero(self):
        assert guess_importance("", role="user") == 0.0

    def test_self_intro_keyword(self):
        assert guess_importance("我叫小明", role="user") == 0.8
        assert guess_importance("我的名字是小红", role="user") == 0.8
        assert guess_importance("我是做开发的", role="user") == 0.8

    def test_preference_keyword(self):
        assert guess_importance("我喜欢编程", role="user") == 0.7
        assert guess_importance("我不喜欢下雨", role="user") == 0.7
        assert guess_importance("我最爱打篮球", role="user") == 0.7

    def test_location_birthday_keyword(self):
        assert guess_importance("我住在北京", role="user") == 0.7
        assert guess_importance("我今年18岁", role="user") == 0.7

    def test_long_content_default(self):
        long_text = "a" * 101
        assert guess_importance(long_text, role="user") == 0.5

    def test_no_match_returns_zero(self):
        assert guess_importance("今天天气不错", role="user") == 0.0


class TestExtractFacts:
    def test_empty_content(self):
        assert extract_facts("") == []

    def test_self_introduction(self):
        facts = extract_facts("我叫小明，我来自上海")
        assert any("[自我介绍]" in f and "小明" in f for f in facts)
        assert any("[位置]" in f and "上海" in f for f in facts)

    def test_preference(self):
        facts = extract_facts("我喜欢打篮球")
        assert any("[偏好]" in f and "打篮球" in f for f in facts)

    def test_no_duplicates(self):
        facts = extract_facts("我叫小明，我的名字是小明")
        assert len([f for f in facts if "自我介绍" in f]) == 1

    def test_multiple_facts(self):
        facts = extract_facts(
            "我叫小红，我今年20岁，我喜欢画画，我来自成都"
        )
        assert len(facts) >= 3
        categories = set()
        for f in facts:
            cat = f.split("]")[0].lstrip("[")
            categories.add(cat)
        assert "自我介绍" in categories
        assert "个人信息" in categories
        assert "偏好" in categories
        assert "位置" in categories

    def test_no_pattern_match(self):
        facts = extract_facts("今天天气真好")
        assert facts == []

    def test_career_pattern(self):
        facts = extract_facts("我是一名程序员")
        assert any("[职业]" in f for f in facts)

    def test_nested_brackets_safe(self):
        facts = extract_facts("我是做[前端]开发的")
        assert len(facts) >= 1
