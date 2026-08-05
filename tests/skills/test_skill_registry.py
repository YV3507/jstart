#!/usr/bin/env python3
# tests/core/test_skill_registry.py
"""
测试 SkillRegistry 模块 — Skill 发现、注册、元数据校验与 AST 静态分析。

覆盖：
  - SkillMeta 数据模型创建与序列化
  - 元数据校验（必填字段、language 合法性、parameters 格式）
  - AST 静态分析（安全代码通过、各类禁止操作被拒绝）
  - SkillRegistry 发现与查询（包结构、单文件、空目录、不存在的 skill）
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.ast_analysis import perform_ast_analysis
from skills.meta import (
    SkillMeta,
    SkillValidationError,
    validate_skill_meta,
)
from skills.registry import SkillRegistry


class TestSkillMeta(unittest.TestCase):
    """测试 SkillMeta 数据模型"""

    def test_skill_meta_creation(self):
        """创建 SkillMeta 并验证字段"""
        meta = SkillMeta(
            name="test_skill",
            description="A test skill",
            language="python",
            timeout=30,
            memory_limit_mb=64,
        )
        self.assertEqual(meta.name, "test_skill")
        self.assertEqual(meta.description, "A test skill")
        self.assertEqual(meta.language, "python")
        self.assertEqual(meta.timeout, 30)
        self.assertEqual(meta.memory_limit_mb, 64)
        self.assertFalse(meta.ast_verified)
        self.assertIsInstance(meta.parameters, dict)
        self.assertEqual(meta.parameters.get("type"), "object")
        self.assertIsInstance(meta.source_path, Path)
        self.assertEqual(meta.mode, "executable")  # 默认值
        self.assertIsNone(meta.skill_md_path)
        self.assertTrue(meta.user_invocable)
        self.assertFalse(meta.disable_model_invocation)

    def test_skill_meta_instruction_mode(self):
        """创建 instruction 模式的 SkillMeta"""
        meta = SkillMeta(
            name="guide_skill",
            description="A guide skill",
            mode="instruction",
            skill_md_path=Path("/fake/path/SKILL.md"),
        )
        self.assertEqual(meta.name, "guide_skill")
        self.assertEqual(meta.mode, "instruction")
        self.assertEqual(meta.language, "python")  # 默认值，不影响
        self.assertEqual(meta.skill_md_path, Path("/fake/path/SKILL.md"))

    def test_skill_meta_from_dict(self):
        """从字典加载元数据"""
        data = {
            "name": "from_dict_skill",
            "description": "Loaded from dict",
            "language": "shell",
            "timeout": 60,
            "memory_limit_mb": 128,
        }
        meta = SkillMeta.from_dict(data, Path("/fake/path.sh"))
        self.assertEqual(meta.name, "from_dict_skill")
        self.assertEqual(meta.description, "Loaded from dict")
        self.assertEqual(meta.language, "shell")
        self.assertEqual(meta.timeout, 60)
        self.assertEqual(meta.memory_limit_mb, 128)
        self.assertEqual(meta.source_path, Path("/fake/path.sh"))

    def test_skill_meta_to_dict(self):
        """序列化为字典时不应包含内部字段"""
        meta = SkillMeta(
            name="test_skill",
            description="desc",
            language="python",
        )
        d = meta.to_dict()
        self.assertEqual(d["name"], "test_skill")
        self.assertEqual(d["description"], "desc")
        self.assertEqual(d["language"], "python")
        self.assertEqual(d["mode"], "executable")
        self.assertNotIn("source_path", d)
        self.assertNotIn("ast_verified", d)


class TestValidateSkillMeta(unittest.TestCase):
    """测试元数据校验"""

    def test_validate_skill_meta_missing_name(self):
        """缺少必填字段 name 时校验失败"""
        meta = SkillMeta(name="")
        with self.assertRaises(SkillValidationError) as ctx:
            validate_skill_meta(meta)
        self.assertIn("name", str(ctx.exception))

    def test_validate_skill_meta_invalid_language(self):
        """非法的 language 校验失败"""
        meta = SkillMeta(name="test", language="javascript")
        with self.assertRaises(SkillValidationError) as ctx:
            validate_skill_meta(meta)
        self.assertIn("language", str(ctx.exception))

    def test_validate_skill_meta_invalid_parameters(self):
        """非 dict 类型的 parameters 校验失败"""
        meta = SkillMeta(name="test", language="python", parameters="not_a_dict")  # type: ignore
        with self.assertRaises(SkillValidationError):
            validate_skill_meta(meta)

    def test_validate_valid_meta(self):
        """合法的元数据应通过校验"""
        meta = SkillMeta(name="valid", language="python")
        validate_skill_meta(meta)  # should not raise

    def test_validate_timeout_out_of_range(self):
        """超时超出范围应校验失败"""
        meta = SkillMeta(name="test", language="python", timeout=0)
        with self.assertRaises(SkillValidationError):
            validate_skill_meta(meta)

        meta.timeout = 301
        with self.assertRaises(SkillValidationError):
            validate_skill_meta(meta)

    def test_validate_memory_out_of_range(self):
        """内存限制超出范围应校验失败"""
        meta = SkillMeta(name="test", language="python", memory_limit_mb=8)
        with self.assertRaises(SkillValidationError):
            validate_skill_meta(meta)

        meta.memory_limit_mb = 2048
        with self.assertRaises(SkillValidationError):
            validate_skill_meta(meta)

    def test_validate_instruction_mode_passes(self):
        """instruction 模式的合法元数据应通过校验"""
        meta = SkillMeta(
            name="guide",
            mode="instruction",
            skill_md_path=Path("/fake/SKILL.md"),
        )
        validate_skill_meta(meta)  # should not raise

    def test_validate_instruction_mode_no_skill_md_path(self):
        """instruction 模式缺少 skill_md_path 应校验失败"""
        meta = SkillMeta(name="guide", mode="instruction")
        with self.assertRaises(SkillValidationError) as ctx:
            validate_skill_meta(meta)
        self.assertIn("instruction", str(ctx.exception))

    def test_validate_instruction_mode_no_language_needed(self):
        """instruction 模式不需要 language 字段"""
        meta = SkillMeta(
            name="guide",
            mode="instruction",
            language="",  # instruction 模式允许空 language
            skill_md_path=Path("/fake/SKILL.md"),
        )
        validate_skill_meta(meta)  # should not raise

    def test_validate_invalid_mode(self):
        """不支持的 mode 应校验失败"""
        meta = SkillMeta(name="test", mode="invalid_mode")
        with self.assertRaises(SkillValidationError) as ctx:
            validate_skill_meta(meta)
        self.assertIn("mode", str(ctx.exception))


class TestYamlFrontmatter(unittest.TestCase):
    """测试 YAML frontmatter 解析"""

    def test_parse_yaml_lines_basic(self):
        """解析简单的 YAML 键值对"""
        lines = [
            'name: "my-skill"',
            "description: A test skill",
            'language: "python"',
        ]
        data: dict = {}
        SkillRegistry._parse_yaml_lines(lines, data)
        self.assertEqual(data["name"], "my-skill")
        self.assertEqual(data["description"], "A test skill")
        self.assertEqual(data["language"], "python")

    def test_parse_yaml_lines_boolean(self):
        """解析布尔值"""
        data: dict = {}
        SkillRegistry._parse_yaml_lines(
            ["user-invocable: true", "disable-model-invocation: false"], data
        )
        self.assertTrue(data["user_invocable"])
        self.assertFalse(data["disable_model_invocation"])

    def test_parse_yaml_lines_int(self):
        """解析整数值"""
        data: dict = {}
        SkillRegistry._parse_yaml_lines(["timeout: 60"], data)
        self.assertEqual(data["timeout"], 60)

    def test_extract_yaml_frontmatter_full(self):
        """完整 YAML frontmatter 提取"""
        content = """---
name: "guide-skill"
description: "A guide skill"
user-invocable: false
---
# Skill Title

Some markdown content here.
"""
        meta, body = SkillRegistry._extract_yaml_frontmatter(
            content, Path("/fake/SKILL.md")
        )
        self.assertEqual(meta.name, "guide-skill")
        self.assertEqual(meta.description, "A guide skill")
        self.assertFalse(meta.user_invocable)
        self.assertIn("Skill Title", body)
        self.assertIn("Some markdown content", body)

    def test_extract_yaml_frontmatter_no_frontmatter(self):
        """没有 frontmatter 时使用全文作为 body"""
        content = "# Just a markdown file\n\nNo frontmatter here."
        meta, body = SkillRegistry._extract_yaml_frontmatter(
            content, Path("/fake/file.md")
        )
        self.assertEqual(meta.name, "file")
        self.assertEqual(body, content)

    def test_extract_yaml_frontmatter_no_closing_delim(self):
        """有 --- 开头但无结束 ---，跳过首行，剩余全当正文"""
        content = '---\nname: "broken"\n# no closing delim\nSome body content'
        meta, body = SkillRegistry._extract_yaml_frontmatter(
            content, Path("/fake/broken.md")
        )
        # 无有效的 frontmatter，应使用文件名默认名
        self.assertEqual(meta.name, "broken")
        # 正文从第2行开始（跳过 --- 首行），未闭合的 frontmatter 行也属于正文
        self.assertIn('name: "broken"', body)
        self.assertIn("Some body content", body)

    def test_parse_yaml_lines_empty_value(self):
        """key: 后无值或空值的处理"""
        data: dict = {}
        SkillRegistry._parse_yaml_lines([
            "key1:",
            'key2: ""',
            "key3: value",
        ], data)
        self.assertEqual(data["key1"], "")
        self.assertEqual(data["key2"], "")
        self.assertEqual(data["key3"], "value")

    def test_parse_yaml_lines_comment_line(self):
        """注释行 (#) 应被跳过"""
        data: dict = {}
        SkillRegistry._parse_yaml_lines([
            "# This is a comment",
            'name: "real-name"',
            "# Another comment",
        ], data)
        self.assertEqual(data["name"], "real-name")
        self.assertNotIn("This is a comment", data)

    def test_parse_yaml_lines_no_colon_line(self):
        """无冒号的行应被跳过"""
        data: dict = {}
        SkillRegistry._parse_yaml_lines([
            "just some text without colon",
            'name: "valid"',
        ], data)
        self.assertEqual(data["name"], "valid")


class TestPerformAstAnalysis(unittest.TestCase):
    """测试 AST 静态分析"""

    def test_ast_analysis_safe_code(self):
        """安全代码应通过 AST 分析"""
        code = "def main(args):\n    pass\n"
        self.assertTrue(perform_ast_analysis(code))

    def test_ast_analysis_import(self):
        """含 import 的代码应被拒绝"""
        code = "import os\n"
        self.assertFalse(perform_ast_analysis(code))

    def test_ast_analysis_exec(self):
        """含 exec 的代码应被拒绝"""
        code = "exec('print(1)')\n"
        self.assertFalse(perform_ast_analysis(code))

    def test_ast_analysis_eval(self):
        """含 eval 的代码应被拒绝"""
        code = "eval('1+1')\n"
        self.assertFalse(perform_ast_analysis(code))

    def test_ast_analysis_open(self):
        """含 open 的代码应被拒绝"""
        code = "open('file.txt')\n"
        self.assertFalse(perform_ast_analysis(code))

    def test_ast_analysis_subprocess(self):
        """含 subprocess 属性调用的代码应被拒绝"""
        code = "subprocess.run(['ls'])\n"
        self.assertFalse(perform_ast_analysis(code))

    def test_ast_analysis_syntax_error(self):
        """语法错误的代码应返回 False"""
        code = "def foo(:\n"
        self.assertFalse(perform_ast_analysis(code))

    def test_ast_analysis_forbidden_name_ref(self):
        """禁止名称作为变量引用应被拒绝"""
        code = "x = eval\n"
        self.assertFalse(perform_ast_analysis(code))


class TestSkillRegistry(unittest.TestCase):
    """测试 SkillRegistry 发现与查询"""

    def test_get_skill_nonexistent(self):
        """不存在的 skill 应返回 None"""
        registry = SkillRegistry(skills_dir="/nonexistent/path")
        result = registry.get_skill("not_a_real_skill")
        self.assertIsNone(result)

    def test_discover_empty_directory(self):
        """空目录发现应返回 0"""
        with tempfile.TemporaryDirectory() as tmpdir:
            registry = SkillRegistry(skills_dir=tmpdir)
            count = registry.discover()
            self.assertEqual(count, 0)
            self.assertEqual(len(registry), 0)

    def test_skill_registry_package_format(self):
        """模拟包结构发现：skill.json + main.py"""
        with tempfile.TemporaryDirectory() as tmpdir:
            skill_dir = Path(tmpdir) / "test_skill"
            skill_dir.mkdir()

            skill_json = {
                "name": "test_skill",
                "description": "A package skill",
                "language": "python",
            }
            (skill_dir / "skill.json").write_text(
                json.dumps(skill_json), encoding="utf-8"
            )
            (skill_dir / "main.py").write_text(
                "def main(args):\n    pass\n", encoding="utf-8"
            )

            registry = SkillRegistry(skills_dir=tmpdir)
            count = registry.discover()
            self.assertEqual(count, 1)

            meta = registry.get_skill("test_skill")
            self.assertIsNotNone(meta)
            assert meta is not None  # type narrowing
            self.assertEqual(meta.name, "test_skill")
            self.assertEqual(meta.description, "A package skill")
            self.assertEqual(meta.language, "python")
            self.assertTrue(meta.ast_verified)  # 安全代码应通过 AST
            self.assertEqual(meta.source_path, skill_dir / "main.py")

            # list_skills 和 get_skill_names 应包含该 skill
            self.assertIn(meta, registry.list_skills())
            self.assertIn("test_skill", registry.get_skill_names())

    def test_skill_registry_single_file(self):
        """模拟单文件发现：带元数据注释的 .py 文件"""
        with tempfile.TemporaryDirectory() as tmpdir:
            pyfile = Path(tmpdir) / "single_skill.py"
            pyfile.write_text(
                '# skill.json\n'
                '# { "name": "single_skill", "description": "A single file skill" }\n'
                '---\n'
                'def main(args):\n'
                '    pass\n',
                encoding="utf-8",
            )

            registry = SkillRegistry(skills_dir=tmpdir)
            count = registry.discover()
            self.assertEqual(count, 1)

            meta = registry.get_skill("single_skill")
            self.assertIsNotNone(meta)
            assert meta is not None  # type narrowing
            self.assertEqual(meta.name, "single_skill")
            self.assertEqual(meta.description, "A single file skill")
            self.assertTrue(meta.ast_verified)

            # 验证缓存了纯净源码
            code = registry.get_skill_code("single_skill")
            self.assertIsNotNone(code)
            assert code is not None  # type narrowing
            self.assertIn("def main", code)
            self.assertNotIn("skill.json", code)

    def test_skill_registry_package_preferred(self):
        """同名包优先于单文件"""
        with tempfile.TemporaryDirectory() as tmpdir:
            # 包结构
            skill_dir = Path(tmpdir) / "dup_skill"
            skill_dir.mkdir()
            (skill_dir / "skill.json").write_text(
                json.dumps({"name": "dup_skill", "description": "Package version"}),
                encoding="utf-8",
            )
            (skill_dir / "main.py").write_text(
                "def main(args):\n    pass\n", encoding="utf-8"
            )

            # 同名单文件（应被忽略）
            (Path(tmpdir) / "dup_skill.py").write_text(
                "def main(args):\n    pass\n", encoding="utf-8"
            )

            registry = SkillRegistry(skills_dir=tmpdir)
            count = registry.discover()
            self.assertEqual(count, 1)

            meta = registry.get_skill("dup_skill")
            self.assertIsNotNone(meta)
            assert meta is not None  # type narrowing
            # 应加载包版本（目录路径，而不是 .py 文件路径）
            self.assertEqual(meta.source_path.parent, skill_dir)

    def test_registry_discover_nonexistent_dir(self):
        """不存在的目录应自动创建并返回 0"""
        with tempfile.TemporaryDirectory() as tmpdir:
            new_dir = Path(tmpdir) / "new_skills"
            registry = SkillRegistry(skills_dir=str(new_dir))
            count = registry.discover()
            self.assertEqual(count, 0)
            self.assertTrue(new_dir.exists())

    def test_skill_registry_markdown_package(self):
        """模拟 SKILL.md 包发现"""
        with tempfile.TemporaryDirectory() as tmpdir:
            skill_dir = Path(tmpdir) / "guide_skill"
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text(
                '---\n'
                'name: "guide-skill"\n'
                'description: "A guide skill"\n'
                '---\n'
                '# Guide Skill\n\nSome instructions here.\n',
                encoding="utf-8",
            )

            registry = SkillRegistry(skills_dir=tmpdir)
            count = registry.discover()
            self.assertEqual(count, 1)

            meta = registry.get_skill("guide-skill")
            self.assertIsNotNone(meta)
            assert meta is not None  # type narrowing
            self.assertEqual(meta.name, "guide-skill")
            self.assertEqual(meta.description, "A guide skill")
            self.assertEqual(meta.mode, "instruction")
            self.assertEqual(meta.language, "")  # instruction 模式 language 为空
            self.assertEqual(meta.skill_md_path, skill_dir / "SKILL.md")

            # 验证 Markdown 正文可获取
            content = registry.get_skill_code("guide-skill")
            self.assertIsNotNone(content)
            assert content is not None  # type narrowing
            self.assertIn("Guide Skill", content)
            self.assertIn("Some instructions here", content)

    def test_skill_registry_markdown_package_lowercase(self):
        """检测小写 skill.md 文件"""
        with tempfile.TemporaryDirectory() as tmpdir:
            skill_dir = Path(tmpdir) / "lowercase_guide"
            skill_dir.mkdir()
            (skill_dir / "skill.md").write_text(
                '---\n'
                'name: "lowercase-guide"\n'
                'description: "Lowercase skill.md"\n'
                '---\n'
                '# Lowercase Guide\n',
                encoding="utf-8",
            )

            registry = SkillRegistry(skills_dir=tmpdir)
            count = registry.discover()
            self.assertEqual(count, 1)

            meta = registry.get_skill("lowercase-guide")
            self.assertIsNotNone(meta)
            assert meta is not None  # type narrowing
            self.assertEqual(meta.mode, "instruction")

    def test_skill_registry_package_with_skill_md(self):
        """包格式 + SKILL.md 场景：skill.json 为主，SKILL.md frontmatter 增强 description"""
        with tempfile.TemporaryDirectory() as tmpdir:
            skill_dir = Path(tmpdir) / "enhanced_skill"
            skill_dir.mkdir()

            (skill_dir / "skill.json").write_text(
                json.dumps({
                    "name": "enhanced_skill",
                    "description": "From json",
                    "language": "python",
                }),
                encoding="utf-8",
            )
            (skill_dir / "main.py").write_text(
                "def main(args):\n    pass\n", encoding="utf-8"
            )
            # SKILL.md 的 frontmatter 应增强 description
            (skill_dir / "SKILL.md").write_text(
                '---\n'
                'description: "Enhanced by SKILL.md"\n'
                '---\n'
                '# Extra info\n',
                encoding="utf-8",
            )

            registry = SkillRegistry(skills_dir=tmpdir)
            count = registry.discover()
            self.assertEqual(count, 1)

            meta = registry.get_skill("enhanced_skill")
            self.assertIsNotNone(meta)
            assert meta is not None  # type narrowing
            # description 被 SKILL.md 增强覆盖
            self.assertEqual(meta.description, "Enhanced by SKILL.md")
            self.assertEqual(meta.language, "python")
            self.assertTrue(meta.ast_verified)

    def test_skill_registry_markdown_package_preferred_over_single_file(self):
        """SKILL.md 包优先于同名单文件 .py"""
        with tempfile.TemporaryDirectory() as tmpdir:
            # SKILL.md 目录包（名与单文件 .py 的 stem 相同）
            skill_dir = Path(tmpdir) / "mixed_skill"
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text(
                '---\n'
                'name: "mixed_skill"\n'
                'description: "From SKILL.md"\n'
                '---\n'
                '# Mixed\n',
                encoding="utf-8",
            )

            # 同名单文件（应被 SKILL.md 包覆盖）
            (Path(tmpdir) / "mixed_skill.py").write_text(
                "def main(args):\n    pass\n", encoding="utf-8"
            )

            registry = SkillRegistry(skills_dir=tmpdir)
            count = registry.discover()
            self.assertEqual(count, 1)

            meta = registry.get_skill("mixed_skill")
            self.assertIsNotNone(meta)
            assert meta is not None  # type narrowing
            self.assertEqual(meta.mode, "instruction")
            self.assertEqual(meta.description, "From SKILL.md")


if __name__ == "__main__":
    unittest.main()
