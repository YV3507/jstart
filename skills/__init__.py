# skills/__init__.py
"""
顶层 Skills 包 — 用户自定义技能（Skill）的发现、注册与安全执行。

从 core/skills/ 剥离为顶层包（见 docs/TODO.md 1.3-④）：
三个模块仅依赖 utils.infra.logger + 包内部，与 core 业务层零依赖。
对外桥接点仅 core/tools/skill_execution.py。
"""
