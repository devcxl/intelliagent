"""插件实现共享底座：ToolSpec 与工具结果信封（不属于任何具体插件）。"""

from src.plugins.shared.result import MAX_RESULT_CHARS, tool_error, tool_success
from src.plugins.shared.tool import ToolSpec

__all__ = ["MAX_RESULT_CHARS", "ToolSpec", "tool_error", "tool_success"]
