"""插件化运行时装配（新架构组合根）：intelliagent.yaml → PluginHost → Engine。

装配顺序：load_config（YAML + {env:} 插值）→ 内置插件 → Entry Points 外部插件。
plugins: 段的 enabled: false 对内置与外部插件统一生效，其余条目以 config 传给对应插件。

本模块是 headless 与 TUI 共用的装配根（AGENTS.md：composition root 归 runtime 层，
避免每个前端各建装配逻辑）；旧 src/runtime/assembly.py 随 #64 删除。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from src.config.yaml_config import IntelliAgentConfig
from src.core.plugin_host import (
    CapabilityKind,
    Plugin,
    PluginConfigError,
    PluginHost,
    PluginLoadError,
    discover_entry_points,
    resolve_plugin,
)
from src.llm.client import ProviderClient
from src.llm.contracts.provider_registry import ModelRegistry, ModelSettings, ProviderSettings
from src.llm.contracts.stream import LLMClient
from src.llm.protocols.anthropic_messages import AnthropicMessagesAdapter
from src.llm.protocols.openai_chat import OpenAIChatAdapter
from src.llm.protocols.openai_responses import OpenAIResponsesAdapter
from src.plugins.basic_tools import BasicToolsPlugin
from src.plugins.mcp import PLUGIN_NAME as MCP_PLUGIN_NAME
from src.plugins.mcp import McpConnector, McpPlugin, McpPluginConfig, McpPluginError
from src.plugins.skill import SkillPlugin
from src.plugins.storage import StoragePlugin


def builtin_plugins(config: IntelliAgentConfig) -> tuple[Plugin, ...]:
    """内置插件集合：basic-tools、storage、skill。

    skill 的项目扫描路径基于 workspace.dir 解析；插件条目里的 enabled/config 仍由
    build_host 统一裁决。mcp 需要异步连接，单独由 MCP 生命周期接线。
    """
    workspace = Path(config.workspace.dir).resolve()
    return (BasicToolsPlugin(), StoragePlugin(), SkillPlugin(workspace=workspace))


PERMISSION_WARNING = (
    "警告: 未安装 permission 插件，本次运行的工具调用将不经确认直接执行（ADR 0008 默认安全姿态）。"
    "面向不可信任务使用前，请先安装 permission 插件。\n"
)

# 敏感值脱敏：错误文本经此输出，避免 {env:} 插值后的密钥经异常/诊断泄出（AGENTS.md）。
_SECRET_PATTERN = re.compile(r"(?i)(sk-[A-Za-z0-9]{8,})|([?&](?:api[_-]?key|token|secret)=)[^&\s\"']+")


def redact_secrets(text: str) -> str:
    """把疑似密钥的值替换为占位符；用于一切面向用户/日志的诊断输出。"""

    def _sub(match: re.Match[str]) -> str:
        return "<redacted>" if match.group(1) else f"{match.group(2)}<redacted>"

    return _SECRET_PATTERN.sub(_sub, text)


def create_llm_client(config: IntelliAgentConfig) -> LLMClient:
    """按配置组装 LLM 客户端：解析默认模型并在启动期校验 provider/model/密钥。"""
    if config.default_model is None:
        raise ValueError("配置缺少 default_model（如 deepseek/deepseek-flash）")
    registry = _build_registry(config)
    registry.resolve(config.default_model)
    adapters = {
        "openai-compatible": OpenAIChatAdapter(),
        "openai": OpenAIResponsesAdapter(),
        "anthropic": AnthropicMessagesAdapter(),
    }
    return ProviderClient(registry, adapters)


def _build_registry(config: IntelliAgentConfig) -> ModelRegistry:
    """配置模型 → llm 运行时声明（边界转换；llm 不导入 pydantic 配置）。"""
    providers = {
        name: ProviderSettings(
            protocol=provider.type,
            api_base=provider.api,
            env=tuple(provider.env),
            models={
                model_id: ModelSettings(
                    wire_model=model.id or model_id,
                    supports_tools=model.tool_call,
                    max_output_tokens=model.limit.output,
                    context_window=model.limit.context,
                )
                for model_id, model in provider.models.items()
            },
        )
        for name, provider in config.providers.items()
    }
    return ModelRegistry(providers)


def build_host(config: IntelliAgentConfig) -> PluginHost:
    """按配置组装 PluginHost：内置插件与 Entry Points 外部插件走同一加载路径。"""
    host = PluginHost()
    for plugin, entry_config in _iter_plugin_sources(config):
        host.load(plugin, entry_config)
    return host


async def connect_mcp_plugins(
    config: IntelliAgentConfig,
    host: PluginHost,
    *,
    connector: McpConnector | None = None,
) -> tuple[McpPlugin, ...]:
    """按 plugins.mcp 配置连接 MCP 服务器并加载插件。

    MCP 是 opt-in：plugins.mcp 缺席或 enabled: false 时返回空；显式启用但连接/发现
    失败时启动失败（能力缺席即功能缺席，不静默降级）。connector 仅用于测试注入。
    """
    entry = config.plugins.get(MCP_PLUGIN_NAME)
    if entry is None or not entry.enabled:
        return ()
    try:
        mcp_config = McpPluginConfig.model_validate(entry.config)
    except ValidationError as exc:
        raise PluginConfigError(f"mcp plugin configuration is invalid: {exc}") from exc

    plugin = McpPlugin(mcp_config, connector=connector)
    try:
        await plugin.connect()
        host.load(plugin, entry.config)
    except McpPluginError as exc:
        await _close_mcp_quietly(plugin)
        raise PluginLoadError(f"mcp plugin: {exc}") from exc
    except BaseException:
        await _close_mcp_quietly(plugin)
        raise
    return (plugin,)


async def _close_mcp_quietly(plugin: McpPlugin) -> None:
    """失败路径的清理：连接已部分建立时尽力关闭，不让清理错误掩盖启动错误。"""
    try:
        await plugin.close()
    except Exception:
        pass


def _iter_plugin_sources(config: IntelliAgentConfig):
    """内置与外部插件统一的启用/配置裁决（消除两段重复加载循环）。"""
    for plugin in builtin_plugins(config):
        entry = config.plugins.get(plugin.manifest.name)
        if entry is not None and not entry.enabled:
            continue
        yield plugin, entry.config if entry is not None else None
    for entry_point in discover_entry_points():
        plugin = resolve_plugin(entry_point)
        entry = config.plugins.get(plugin.manifest.name)
        if entry is not None and not entry.enabled:
            continue
        yield plugin, entry.config if entry is not None else None


def permission_warning(host: PluginHost) -> str | None:
    """ADR 0008 姿态：有工具且无 PERMISSION 能力时返回警告文本，否则 None。

    TUI 用它把警告渲染进消息流（避免运行中写 stderr 破坏终端画面），
    headless 用它写 stderr。
    """
    if host.capabilities(CapabilityKind.TOOL) and not host.capabilities(CapabilityKind.PERMISSION):
        return PERMISSION_WARNING
    return None


def warn_missing_permission_plugin(host: PluginHost, stderr: TextIO) -> None:
    """ADR 0008 姿态：本次运行有工具（可能产生副作用）且无 PERMISSION 能力时显著警告。

    零工具的 run 没有可拦截的动作，不警告（US45：a run that would *need* permission）。
    """
    warning = permission_warning(host)
    if warning is not None:
        stderr.write(warning)
        stderr.flush()
