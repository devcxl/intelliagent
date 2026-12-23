"""包分层守卫：每个 src 包必须归层，跨包依赖只能指向更低层。"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
DOC_PATH = REPO_ROOT / "docs" / "architecture" / "package-dependency-graph.md"

# 层号越小越底层；跨包依赖必须满足 layer[source] > layer[target]。
EXPECTED_LAYERS: dict[str, int] = {
    "src": 0,
    "src.utils": 0,
    "src.config": 0,
    "src.llm.contracts": 0,
    "src.core.plugin_host": 1,
    "src.llm.protocols": 1,
    "src.plugins.shared": 1,
    "src.llm": 2,
    "src.core": 3,
    "src.plugins": 4,
    "src.plugins.basic_tools": 4,
    "src.plugins.mcp": 4,
    "src.plugins.skill": 4,
    "src.plugins.storage": 4,
    "src.runtime": 5,
    "src.tui": 6,
    "src.headless": 6,
}


def _discover_packages() -> set[str]:
    packages: set[str] = set()
    for init in SRC_ROOT.rglob("__init__.py"):
        packages.add(".".join(init.parent.relative_to(REPO_ROOT).parts))
    return packages


def _discover_modules() -> set[str]:
    modules: set[str] = set()
    for path in SRC_ROOT.rglob("*.py"):
        parts = list(path.relative_to(REPO_ROOT).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        modules.add(".".join(parts))
    return modules


def _resolve_relative(base_package: str, level: int, module: str | None) -> str:
    parts = base_package.split(".")
    prefix = parts[: len(parts) - (level - 1)]
    if module:
        prefix.extend(module.split("."))
    return ".".join(prefix)


def _package_of(module: str, packages: set[str]) -> str:
    parts = module.split(".")
    for size in range(len(parts), 0, -1):
        candidate = ".".join(parts[:size])
        if candidate in packages:
            return candidate
    return "src"


def _collect_package_edges() -> set[tuple[str, str]]:
    packages = _discover_packages()
    modules = _discover_modules()
    edges: set[tuple[str, str]] = set()

    for path in SRC_ROOT.rglob("*.py"):
        module = ".".join(
            list(path.relative_to(REPO_ROOT).with_suffix("").parts)[:-1]
            if path.name == "__init__.py"
            else list(path.relative_to(REPO_ROOT).with_suffix("").parts)
        )
        is_package_init = path.name == "__init__.py"
        base_package = module if is_package_init else module.rsplit(".", 1)[0]
        source_package = _package_of(module, packages)
        tree = ast.parse(path.read_text(encoding="utf-8"))

        for node in ast.walk(tree):
            targets: list[str] = []
            if isinstance(node, ast.Import):
                targets.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                target = _resolve_relative(base_package, node.level, node.module) if node.level else (node.module or "")
                targets.append(target)
                for alias in node.names:
                    if alias.name != "*":
                        targets.append(f"{target}.{alias.name}" if target else alias.name)

            for target in targets:
                if target != "src" and not target.startswith("src."):
                    continue
                if target not in modules and target not in packages:
                    continue
                target_package = _package_of(target, packages)
                if source_package != target_package:
                    edges.add((source_package, target_package))

    return edges


def test_every_package_has_a_layer() -> None:
    packages = _discover_packages()
    assert packages == set(EXPECTED_LAYERS), (
        f"未归层包: {sorted(packages - set(EXPECTED_LAYERS))}; 已失效层配置: {sorted(set(EXPECTED_LAYERS) - packages)}"
    )


def test_cross_package_dependencies_only_point_downward() -> None:
    violations = [
        f"{source}(L{EXPECTED_LAYERS[source]}) -> {target}(L{EXPECTED_LAYERS[target]})"
        for source, target in sorted(_collect_package_edges())
        if EXPECTED_LAYERS[source] <= EXPECTED_LAYERS[target]
    ]
    assert not violations, "发现同层或向上的跨包依赖:\n" + "\n".join(violations)


def test_dependency_graph_is_acyclic() -> None:
    graph: dict[str, list[str]] = {}
    for source, target in _collect_package_edges():
        graph.setdefault(source, []).append(target)

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str, path: list[str]) -> None:
        if node in visiting:
            raise AssertionError(f"发现循环依赖: {' -> '.join([*path, node])}")
        if node in visited:
            return
        visiting.add(node)
        for neighbor in graph.get(node, []):
            visit(neighbor, [*path, node])
        visiting.remove(node)
        visited.add(node)

    for package in sorted(_discover_packages()):
        visit(package, [])


def _collect_module_edges() -> set[tuple[str, str]]:
    modules = _discover_modules()
    edges: set[tuple[str, str]] = set()

    for path in SRC_ROOT.rglob("*.py"):
        parts = list(path.relative_to(REPO_ROOT).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        module = ".".join(parts)
        base_package = module if path.name == "__init__.py" else module.rsplit(".", 1)[0]
        tree = ast.parse(path.read_text(encoding="utf-8"))

        for node in ast.walk(tree):
            targets: list[str] = []
            if isinstance(node, ast.Import):
                targets.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                target = _resolve_relative(base_package, node.level, node.module) if node.level else (node.module or "")
                targets.append(target)
                for alias in node.names:
                    if alias.name != "*":
                        targets.append(f"{target}.{alias.name}" if target else alias.name)

            for target in targets:
                if target in modules and target != module:
                    edges.add((module, target))

    return edges


def test_module_dependency_graph_is_acyclic() -> None:
    graph: dict[str, list[str]] = {}
    for source, target in _collect_module_edges():
        graph.setdefault(source, []).append(target)

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str, path: list[str]) -> None:
        if node in visiting:
            raise AssertionError(f"发现模块循环依赖: {' -> '.join([*path, node])}")
        if node in visited:
            return
        visiting.add(node)
        for neighbor in graph.get(node, []):
            visit(neighbor, [*path, node])
        visiting.remove(node)
        visited.add(node)

    for module in sorted(_discover_modules()):
        visit(module, [])


def test_dependency_graph_document_lists_every_package() -> None:
    assert DOC_PATH.exists(), f"缺少包依赖图文档: {DOC_PATH}"
    document = DOC_PATH.read_text(encoding="utf-8")
    missing = sorted(package for package in _discover_packages() if package not in document)
    assert not missing, f"依赖图文档缺少包: {missing}"
