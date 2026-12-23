# 包依赖图与分层约束

> 适用范围：`src/` 下的全部 Python 包。
> 约束：每个包固定属于一层；跨包依赖只能从高层指向低层，禁止同层跨包依赖与向上依赖。

## 分层

层号越小越底层。上层通过低层暴露的契约协作，低层不得反向引用上层。

| 层级 | 包 | 职责 | 依赖（全部指向更低层） |
|---|---|---|---|
| L0 | `src` | 项目根包（仅 `__init__.py`） | 无 |
| L0 | `src.utils` | 与业务无关的通用工具（`PathPolicy`） | 无 |
| L0 | `src.config` | YAML 配置读取、Provider 配置模型 | 无 |
| L0 | `src.llm.contracts` | 流事件协议、`ProviderError`、Model Ref 解析 | 无 |
| L1 | `src.core.plugin_host` | Plugin / Manifest / Capability 契约与插件宿主 | 无 |
| L1 | `src.llm.protocols` | 线协议适配器契约与实现 | `src.llm.contracts` |
| L1 | `src.plugins.shared` | 插件实现共享的 `ToolSpec` 与工具结果信封 | 无 |
| L2 | `src.llm` | LLM 编排层（重试、abort、usage 账本、错误进流） | `src.llm.contracts`、`src.llm.protocols` |
| L3 | `src.core` | Engine 循环、工具流水线、turn hook、压缩、事件与 Observation 模型 | `src.core.plugin_host`、`src.llm.contracts` |
| L4 | `src.plugins` | 内置插件容器（仅 `__init__.py`） | 无 |
| L4 | `src.plugins.basic_tools` | read / write / bash / edit / grep 工具插件 | `src.core.plugin_host`、`src.plugins.shared`、`src.utils` |
| L4 | `src.plugins.mcp` | MCP 工具接入插件 | `src.core.plugin_host`、`src.plugins.shared` |
| L4 | `src.plugins.skill` | Skill 加载与 prompt 注入插件 | `src.core`、`src.core.plugin_host`、`src.plugins.shared` |
| L4 | `src.plugins.storage` | SQLite append-only 存储插件 | `src.core.plugin_host` |
| L5 | `src.runtime` | 组合根与会话编排（配置 → PluginHost → Engine） | `src.config`、`src.core`、`src.core.plugin_host`、`src.llm`、`src.llm.contracts`、`src.llm.protocols`、`src.plugins.basic_tools`、`src.plugins.mcp`、`src.plugins.skill`、`src.plugins.storage` |
| L6 | `src.tui` | Textual 交互式前端 | `src.config`、`src.core`、`src.core.plugin_host`、`src.llm.contracts`、`src.runtime` |
| L6 | `src.headless` | 无交互执行入口 | `src.config`、`src.core`、`src.core.plugin_host`、`src.llm.contracts`、`src.runtime` |

## 依赖图

箭头表示“导入/依赖”，方向由上层指向下层。

```mermaid
flowchart TB
    subgraph L6["L6 入口层"]
        tui["src.tui"]
        headless["src.headless"]
    end

    subgraph L5["L5 组合根"]
        runtime["src.runtime"]
    end

    subgraph L4["L4 能力层"]
        plugins["src.plugins"]
        basic_tools["src.plugins.basic_tools"]
        mcp["src.plugins.mcp"]
        skill["src.plugins.skill"]
        storage["src.plugins.storage"]
    end

    subgraph L3["L3 内核层"]
        core["src.core"]
    end

    subgraph L2["L2 模型编排层"]
        llm["src.llm"]
    end

    subgraph L1["L1 契约与适配层"]
        plugin_host["src.core.plugin_host"]
        protocols["src.llm.protocols"]
        shared["src.plugins.shared"]
    end

    subgraph L0["L0 基础层"]
        root["src"]
        utils["src.utils"]
        config["src.config"]
        contracts["src.llm.contracts"]
    end

    tui --> runtime
    tui --> core
    tui --> plugin_host
    tui --> contracts
    tui --> config

    headless --> runtime
    headless --> core
    headless --> plugin_host
    headless --> contracts
    headless --> config

    runtime --> core
    runtime --> plugin_host
    runtime --> llm
    runtime --> protocols
    runtime --> contracts
    runtime --> config
    runtime --> basic_tools
    runtime --> mcp
    runtime --> skill
    runtime --> storage

    basic_tools --> plugin_host
    basic_tools --> shared
    basic_tools --> utils
    mcp --> plugin_host
    mcp --> shared
    skill --> core
    skill --> plugin_host
    skill --> shared
    storage --> plugin_host

    core --> plugin_host
    core --> contracts

    llm --> contracts
    llm --> protocols
    protocols --> contracts
```

## 依赖边清单

以下为 `src/` 内实际跨包导入边，均满足 `layer(源) > layer(目标)`：

- `src.core` → `src.core.plugin_host`、`src.llm.contracts`
- `src.headless` → `src.config`、`src.core`、`src.core.plugin_host`、`src.llm.contracts`、`src.runtime`
- `src.llm` → `src.llm.contracts`、`src.llm.protocols`
- `src.llm.protocols` → `src.llm.contracts`
- `src.plugins.basic_tools` → `src.core.plugin_host`、`src.plugins.shared`、`src.utils`
- `src.plugins.mcp` → `src.core.plugin_host`、`src.plugins.shared`
- `src.plugins.skill` → `src.core`、`src.core.plugin_host`、`src.plugins.shared`
- `src.plugins.storage` → `src.core.plugin_host`
- `src.runtime` → `src.config`、`src.core`、`src.core.plugin_host`、`src.llm`、`src.llm.contracts`、`src.llm.protocols`、`src.plugins.basic_tools`、`src.plugins.mcp`、`src.plugins.skill`、`src.plugins.storage`
- `src.tui` → `src.config`、`src.core`、`src.core.plugin_host`、`src.llm.contracts`、`src.runtime`

`src` 与 `src.plugins` 为容器包，无跨包依赖边。

## 约束与校验

1. 新增包必须在上表和 `tests/unit/test_package_layers.py` 的 `EXPECTED_LAYERS` 中登记层级。
2. 跨包导入必须指向严格更低的层级；同层跨包依赖视为违规。
3. 依赖解析覆盖绝对导入、相对导入以及 `TYPE_CHECKING` 块中的静态导入。
4. 包依赖图必须无环；当前包级与模块级依赖均无环。

校验命令：

```bash
uv run pytest tests/unit/test_package_layers.py -q
```
