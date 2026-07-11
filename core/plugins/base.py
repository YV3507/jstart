# core/plugins/base.py
"""
Agent 插件基类。

所有 Agent 插件必须继承此类。基类提供了 5 个可选的钩子方法，
子类只需覆盖需要的方法，不用的方法可以跳过（默认空实现）。

每个钩子都接收一个 mutable 的 ctx 上下文，插件可通过
ctx["plugin_data"] 字典在各钩子间共享状态。

与压缩系统的兼容性：
    如果插件向 messages 中注入了需要保护的消息（不希望被压缩回收），
    请在消息字典中添加 "_plugin_meta": True 标记。
    压缩逻辑会自动保护带有此标记的消息不被压缩或回收。
"""

from abc import ABC
from typing import Any, Dict, List, Optional


class AgentPlugin(ABC):
    """Agent 插件基类。

    子类需设置 name、description 等元数据属性，
    并选择性重写各钩子方法。

    Attributes:
        name: 插件名称（用于日志和配置引用）
        version: 插件版本号
        description: 插件功能描述
    """

    name: str = ""
    version: str = "1.0.0"
    description: str = ""

    # ── 生命周期钩子 ──────────────────────────────────────────
    # 所有钩子都有默认空实现，子类按需覆盖即可。

    async def on_after_compaction(
        self, messages: List[Dict[str, Any]], ctx: Dict[str, Any]
    ) -> None:
        """压缩完成后调用。

        此时 messages 刚经过压缩处理，插件可以：
        - 修正压缩后的消息结构
        - 重新注入被压缩掉的重要上下文
        - 检测并补充消息序列的完整性

        Args:
            messages: 压缩后的消息列表（可原地修改）
            ctx: 运行上下文（含 conversation_id、iteration 等）
        """
        pass

    async def on_before_llm(
        self, messages: List[Dict[str, Any]], ctx: Dict[str, Any]
    ) -> None:
        """LLM 调用前调用。

        这是最常用的钩子，插件可以：
        - 插入额外的系统提示词
        - 注入记忆或上下文信息
        - 过滤/屏蔽敏感内容
        - 修改消息顺序

        如果注入的消息不希望被压缩移除，请添加 _plugin_meta=True 标记。

        Args:
            messages: 即将发送给 LLM 的消息列表（可原地修改）
            ctx: 运行上下文
        """
        pass

    async def on_before_tool(
        self, tool_name: str, arguments: Dict[str, Any], ctx: Dict[str, Any]
    ) -> None:
        """工具执行前调用。

        插件可以：
        - 修改工具参数（直接修改 arguments 字典）
        - 记录工具调用日志
        - 根据上下文调整参数（如限制搜索范围）

        Args:
            tool_name: 即将执行的工具名称
            arguments: 工具参数字典（可原地修改）
            ctx: 运行上下文
        """
        pass

    async def on_after_tool(
        self, tool_name: str, result: str, ctx: Dict[str, Any]
    ) -> Optional[str]:
        """工具执行后调用。

        插件可以：
        - 对工具返回结果做脱敏处理
        - 润色或格式化工具结果
        - 根据结果决定是否重试

        Args:
            tool_name: 已执行的工具名称
            result: 工具返回的原始结果字符串
            ctx: 运行上下文

        Returns:
            如果返回非 None 字符串，将替换原始结果。
            返回 None 表示使用原始结果。
        """
        return None

    async def on_before_output(
        self, messages: List[Dict[str, Any]], ctx: Dict[str, Any]
    ) -> None:
        """最终输出前调用。

        此时 final_answer 已确定，插件可以：
        - 检查最终回复内容
        - 追加额外信息（如来源引用、免责声明）
        - 做最后的格式调整

        注意：此阶段 messages 已包含最终回复，
        插件可通过 ctx["final_answer"] 获取纯文本回复。

        Args:
            messages: 完整的消息列表（可原地修改）
            ctx: 运行上下文
        """
        pass
