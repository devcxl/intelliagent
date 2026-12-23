"""工具执行观察模型（CONTEXT 术语：Observation）。

Observation 是工具流水线、事件协议与 turn hook 的共同数据契约，放在独立模块避免 core
内部形成 ``agent_events ↔ tool_pipeline ↔ turn_hooks`` 的循环依赖。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

ObservationStatus = Literal["success", "denied", "error"]
"""Observation 的真实状态：success 执行成功 / denied 被 hook 阻止 / error 校验、执行或 hook 故障。"""


@dataclass(frozen=True)
class Observation:
    """一次工具执行的结果记录（CONTEXT 术语：Observation）。

    content 是给模型看的结果文本，error 是给 UI 与日志的诊断；status 见 ObservationStatus。
    terminate 是工具的停止请求（结果信封 ``{"terminate": true}`` 或 afterToolCall 改写设置）：
    一个批次全部 terminate 才停循环（pi 语义，引擎裁决）。
    """

    tool_call_id: str
    name: str
    arguments: Mapping[str, Any]
    content: str
    status: ObservationStatus
    error: str | None = None
    duration_ms: float = 0.0
    terminate: bool = False
