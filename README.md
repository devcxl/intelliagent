# IntelliAgent

基于投影式压缩引擎的插件化编码智能体框架。受 Claude Code、Codex、OpenCode 与 pi（badlogic/pi-mono）启发，强调**可解释性**、**插件化能力面**和**架构即产出**。

> **安全提示（ADR 0008）**：发行版不捆绑 permission 插件——未安装 permission 插件时，所有工具调用（含 bash）**不经确认直接执行**。面向不可信任务使用前，请先安装 permission 插件。

## 架构

```
src/
├── core/         Engine（双层循环状态机）+ 插件宿主（PluginHost）+ 工具流水线 + 投影式压缩
├── plugins/      内置插件：basic_tools（read/write/bash/edit/grep）、mcp、skill、storage
├── llm/          contracts（流协议）、protocols（适配器）与编排层（重试/abort/usage）
├── config/       YAML 配置（intelliagent.yaml + {env:VAR} 插值）
├── utils/        通用工具（路径策略）
├── runtime/      组合根（plugin_assembly：配置 → PluginHost → Engine）
├── tui/          Textual TUI（消息流 + 流式渲染 + 工具折叠）
└── headless/     无头模式（CLI 任务进、JSON Lines 事件出）
```

**核心数据流**：`TUI/Headless → Engine → LLM ProviderClient/Adapter → ToolPipeline → PluginHost(Capability) → Storage`

包依赖图与分层约束见 `docs/architecture/package-dependency-graph.md`。

**插件契约**（ADR 0007）：Manifest + Plugin Protocol，Entry Points 是第三方插件的唯一发现入口，内置插件走同一契约。能力类型：tool / hook / permission / storage——一个插件可注册多种能力。memory、permission 等由外部插件承载。

**引擎**（ADR 0010，复刻 pi）：双层循环状态机、stopReason 三分类、steering/follow-up 插话、turn 边界 hooks、投影式压缩（原始记录永不删除，上下文每次请求现算）、稳定的 leading system prompt（preamble/rules/cwd/tools）。

## 快速开始

```bash
# 安装依赖
uv sync --extra dev

# 配置（字段与注释见示例文件）
cp intelliagent.yaml.example intelliagent.yaml
```

环境变量插值：`"{env:OPENAI_API_KEY}"` / `"{env:VAR:default}"`（引号必须保留）。

### Provider 与自定义端点

配置以 provider 为中心：`default_model` 选择模型，`providers` 声明线协议、端点、密钥来源与模型清单。

```yaml
default_model: deepseek/deepseek-flash

providers:
  deepseek:
    type: openai-compatible
    api: https://api.deepseek.com
    env: [DEEPSEEK_API_KEY]
    models:
      deepseek-flash:
        id: deepseek-flash
        limit:
          context: 1048576
          output: 393216
```

- `type` 决定线协议：`openai-compatible` 走 Chat Completions，`openai` 走 Responses（`/v1/responses`），`anthropic` 走 Messages（`/v1/messages`）。
- `env` 按顺序取第一个非空环境变量；`openai` 缺省 `OPENAI_API_KEY`，`anthropic` 缺省 `ANTHROPIC_API_KEY`；`openai-compatible` 留空表示不要求密钥（适配器仍发送占位 Authorization，端点应忽略鉴权）。
- 密钥只从环境变量读取，不写进 YAML；`default_model` 的 provider/model 与密钥在启动时校验。
- `models` 的键是 Model Ref 的第二段，`id` 缺省等于键并作为线上模型名。
- `limit.output` 作为请求未指定时的默认输出上限；`tool_call: false` 时请求不下发工具。
- `reasoning` / `cost` / `modalities` 等元数据可声明，当前不产生行为（示例文件中标注为「仅声明」）。

```yaml
providers:
  openai:
    type: openai              # Responses；api/env 可省略，使用官方缺省
    models:
      gpt-5: {}
  anthropic:
    type: anthropic           # Messages
    models:
      claude-sonnet-4-5: {}
```

端点需支持所选协议的流式响应与 function calling；Agent 依赖工具调用，
不支持工具的模型需把 `tool_call` 设为 `false` 才能纯聊天。usage 建议回传（缺失时该响应记为 None）。

### 无头模式（脚本化）

```bash
# 任务参数进、JSON Lines 事件流出
uv run intelliagent run "读取 README.md 并总结"

# stdin 进
echo "任务" | uv run intelliagent run

# 免安装形态
uv run python -m src.headless run "任务"
```

退出码：`0` 成功收束（settled/terminated）、`1` 运行失败/中止、`2` 启动失败。
每次运行创建独立会话，不续接数据库中的上次会话。

### TUI（交互式）

```bash
uv run python -m src.tui
```

消息流 + 多行编辑器（3–8 行自适应）+ 工具调用折叠 + 状态栏；键位与展示契约为 ADR 0012（修订 ADR 0009 的单行输入决策）。

#### 键位

| 按键 | 语义 |
|------|------|
| `Enter` | 空闲时开始一次 run；运行中作为 steer 插入当前循环；run 已收束但 worker 尚未回收时转走 follow_up |
| `Alt+Enter` | 运行中作为 follow_up 排队，本轮收束后执行；空闲时与 `Enter` 等价 |
| `Shift+Enter` / `Ctrl+J` | 插入换行 |
| `Esc` | 中止正在运行的 run：模型流尽快停下，执行中的工具不打断，工具结束后收束 |
| `Ctrl+C` | 有选中文本时复制；输入非空时清空；输入为空时退出 |
| `Ctrl+D` | 输入非空时删除光标右侧字符；输入为空时退出 |
| `Ctrl+Q` | 任何时刻立即退出 |
| `Ctrl+O` | 整体切换工具输出：存在折叠面板时全部展开，否则全部折叠 |
| `PgUp` / `PgDn` | 消息流上翻/下翻一页 |
| `Ctrl+Home` / `Ctrl+End` | 跳到消息流顶部 / 回到最新输出 |
| `Ctrl+P` / `Ctrl+N` | 浏览本次会话的提示词历史（旧/新，内存保留最近 100 条） |

`Shift+Enter` 依赖终端键盘协议；不支持该协议的终端用 `Ctrl+J` 换行。

#### 展示

- assistant 消息按 Markdown 流式渲染（代码块、列表、表格）；user 与 system 为纯文本，分别用 accent 与 warning 色区分；三类消息都不显示角色标签，用户输入不会被当作 Markdown 解析。
- 工具面板运行中自动展开，结束后自动折叠为一行摘要（工具名、状态、耗时）；展开正文最高 20 行并在面板内滚动，`Ctrl+O` 整体切换。
- 状态栏依次显示运行状态与耗时、模型、本轮 token（输入 `↑` / 输出 `↓`）、工作目录（home 前缀缩略为 `~`）。
- 消息流贴底时自动跟随新输出；手动上滚后停止跟随，`Ctrl+End` 或滚回底部恢复。

TUI 会自动续接同一数据库中的 `tui` 会话；删除 `intelliagent.db` 可重置。
自动压缩在配置了模型 `limit.context` 时生效；未配置时只持久化、不压缩。

Skill 默认扫描工作区下的 `.agents/skills` 与 `~/.config/opencode/skills`；可用 `plugins.skill.config` 覆盖路径，或用 `plugins.skill.enabled: false` 关闭。

MCP 是 opt-in：在 `plugins.mcp.config.servers` 配置服务器后，TUI/Headless 启动时会连接并发现工具；连接失败或未发现工具会直接启动失败。示例见 `intelliagent.yaml.example`。

## 插件开发

第三方插件经 Entry Points 发现（group `intelliagent.plugins`）：

```python
# my_plugin.py
from src.core.plugin_host import CapabilityDeclaration, CapabilityKind, Manifest

class MyPlugin:
    manifest = Manifest(
        name="my-plugin", version="0.1.0", api_version=1,
        capabilities=(CapabilityDeclaration(kind=CapabilityKind.TOOL, name="my.tool"),),
        config_schema=MyConfig,  # 可选：pydantic 配置 schema
    )

    def register(self, registrar, config):
        registrar.register(CapabilityKind.TOOL, "my.tool", my_tool_provider)
```

```toml
# pyproject.toml
[project.entry-points."intelliagent.plugins"]
my-plugin = "my_plugin:MyPlugin"
```

Permission 能力直接作为 `beforeToolCall`（provider 为 async callable 或 `BeforeToolCallHook`），排在通用 Hook 之前；Hook 能力（beforeToolCall/afterToolCall/turn 边界）可实现 memory 等外部插件。内核不捆绑 permission 实现（ADR 0008），契约见 `docs/dev/permission-plugin.md`。

## 内置工具

| 工具 | 说明 |
|------|------|
| `read` | 分页读取（offset/limit + 续读提示，输出限额） |
| `write` | 写文件（只返回成功消息，不回灌内容） |
| `bash` | 命令执行（进程组 kill、输出落盘 offload、超时封顶） |
| `edit` | 精确匹配编辑（返回 diff，多匹配需显式策略） |
| `grep` | ripgrep 检索（匹配数/行宽限额，缺依赖可诊断） |

## 测试

```bash
uv run pytest --tb=short
uv run ruff check . && uv run ruff format --check .
```

测试策略：fake SDK / FakeLLM 注入，不触网；`tests/headless/test_provider_smoke.py` 用本地 mock 端点验证真实 HTTP 链路。真实 provider 需自行配置密钥后以集成方式验证。

## 模块职责

| 模块 | 职责 |
|------|------|
| `src/core/` | 引擎循环、插件宿主、工具流水线、压缩。无 provider 细节，无持久化实现。 |
| `src/plugins/` | 内置插件（能力实现）。与外部插件走同一契约。 |
| `src/llm/` | 流协议、编排层（重试/abort/usage）与协议适配器。无 agent 循环策略。 |
| `src/runtime/` | 组合根：配置 → PluginHost → Engine。 |
| `src/config/` | YAML 配置读取。无业务逻辑。 |
| `src/tui/` / `src/headless/` | 前端，仅消费引擎事件流。 |

## License

MIT
