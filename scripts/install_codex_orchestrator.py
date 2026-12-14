"""Install the Codex Orchestrator plugin from a workspace checkout."""

import argparse
import ast
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile


PLUGIN = "codex-orchestrator"
BRIDGE = "bridge"
SIDECAR = Path("sidecars", "codex_history")
RUNTIME_FILES = (
    "sidecar.json", "package.json", "jobs_reader.mjs", "main.mjs", "index.html", "app.js", "styles.css",
)
MANIFEST_KEYS = {
    "name", "description", "logo", "suggestedPrompts", "displayName", "version",
    "author", "homepage", "repository", "disabled",
}
NPM_CODEX = Path(
    "npm", "node_modules", "@openai", "codex", "node_modules", "@openai",
    "codex-win32-x64", "vendor", "x86_64-pc-windows-msvc", "bin", "codex.exe",
)


def myass_root() -> Path | None:
    configured = os.environ.get("MYASS_ROOT") or ("D:/MyAss" if os.name == "nt" else "")
    if not configured:
        return None
    path = Path(configured)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError("MYASS_ROOT must be an absolute directory without redirects.")
    return path


def read_text(file: Path) -> str:
    return file.read_text(encoding="utf-8")


def as_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def executable(value: str) -> Path | None:
    candidate = Path(value).expanduser()
    if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)):
        return Path(os.path.abspath(candidate))
    found = shutil.which(value)
    return Path(os.path.abspath(found)) if found else None


def detect_python(override: str | None) -> Path:
    found = executable(override or sys.executable)
    if found is None:
        raise ValueError("找不到 Python 可执行文件。请用 --python-exe 指定本机路径。")
    # Keep a virtual environment's launcher path even if it is a symlink.
    return found


def detect_codex(override: str | None) -> Path:
    if override:
        found = executable(override)
        if found is not None:
            return found
        raise ValueError(f"找不到 --codex-exe 指定的可执行文件 {override!r}。")
    configured = os.environ.get("CODEX_EXE_PATH", "").strip()
    if configured and (found := executable(configured)):
        return found
    appdata = os.environ.get("APPDATA")
    if os.name == "nt" and appdata and (found := executable(str(Path(appdata) / NPM_CODEX))):
        return found
    for name in ("codex.exe", "codex"):
        if found := shutil.which(name):
            return Path(os.path.abspath(found))
    raise ValueError("找不到 Codex 可执行文件。请安装 Codex 或用 --codex-exe 指定本机路径。")


def configure_mcp(file: Path, python: Path, codex: Path, cwd: Path, global_target: bool) -> str:
    config = {} if global_target or not file.exists() else json.loads(read_text(file))
    servers = config.setdefault("mcpServers", {})
    # Do not start a second bridge when upgrading an upstream workspace.
    if "codex-orchestrator-bridge" in servers:
        if BRIDGE in servers:
            raise ValueError("Both bridge names exist. Resolve the duplicate configuration first.")
        servers[BRIDGE] = servers.pop("codex-orchestrator-bridge")
    server = servers.setdefault(BRIDGE, {})
    server.update(command=str(python), args=["-u", str(file.parent / "server" / "codex_async_mcp.py")])
    env = server.setdefault("env", {})
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", CODEX_EXE_PATH=str(codex), CODEX_DEFAULT_CWD=str(cwd))
    store = myass_root()
    if store:
        env.update(MYASS_ROOT=str(store), CODEX_JOBS_ROOT=str(store / "runtime" / "jobs"),
                   MYASS_DEFAULT_MODEL="gpt-6.3-astra")
    elif global_target:
        env["CODEX_JOBS_ROOT"] = str(Path.home() / ".codex" / "orchestrator_jobs")
    return as_json(config)


def portable_server(source: str) -> str:
    """Replace the legacy Windows fallback in the installed copy only."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "DEFAULT_CODEX_EXE" for target in node.targets
        ):
            lines = source.splitlines(keepends=True)
            lines[node.lineno - 1:node.end_lineno] = ['DEFAULT_CODEX_EXE = "codex"\n']
            return "".join(lines)
    return source


def portable_skill(source: str) -> str:
    source = source.replace(
        "遵循 `GEMINI.md` 的", "遵循插件内 `rules/AGENTS.md` 的",
    )
    return re.sub(r"（例如 `[A-Za-z]:[^\x60]+`）", "", source)


def platform_node_command(override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()
    return "node.exe" if os.name == "nt" else "node"


def adapt_sidecar_json(source: str, node_cmd: str) -> str:
    data = json.loads(source)
    if data.get("command") == node_cmd:
        return source
    data["command"] = node_cmd
    return as_json(data)


def assert_within_root(target: Path, root: Path) -> None:
    root_resolved = root.resolve()
    current = target.parent
    checked: list[Path] = []
    while True:
        checked.append(current)
        if current == root or current == current.parent:
            break
        current = current.parent
    for ancestor in reversed(checked):
        if ancestor.exists() and ancestor.is_symlink():
            raise ValueError(f"Refusing to traverse symlink inside install root: {ancestor}")
    if target.exists() and target.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink target: {target}")
    resolved_parent = target.parent.resolve()
    try:
        resolved_parent.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"Target escapes install root ({root_resolved}): {target}") from exc


def build_plan(args: argparse.Namespace, root: Path) -> dict[Path, str]:
    workspace = root / ".agents" / "plugins" / PLUGIN
    ui = root / "codex-history-ui"
    include_history_ui = not getattr(args, "without_history_ui", False)
    node_cmd = platform_node_command(getattr(args, "node_command", None))
    manifest = json.loads(read_text(workspace / "plugin.json"))
    manifest = {key: value for key, value in manifest.items() if key in MANIFEST_KEYS}
    manifest["logo"] = "assets/logo.svg"
    shared: dict[Path, str] = {
        Path("plugin.json"): as_json(manifest),
        Path("assets", "logo.svg"): read_text(ui / "assets" / "logo.svg"),
    }
    if include_history_ui:
        for file in RUNTIME_FILES:
            raw = read_text(ui / SIDECAR / file)
            if file == "sidecar.json":
                raw = adapt_sidecar_json(raw, node_cmd)
            shared[SIDECAR / file] = raw
    plan = {}
    workspace_mcp = workspace / "mcp_config.json"
    install_workspace = args.target in {"workspace", "all"}
    install_global = args.target in {"global", "all"}
    refresh_workspace = install_workspace and (args.refresh_mcp or not workspace_mcp.exists())
    if install_global or refresh_workspace:
        python = detect_python(args.python_exe)
        codex = detect_codex(args.codex_exe)
    if install_workspace:
        plan.update({workspace / file: text for file, text in shared.items()})
        if refresh_workspace:
            plan[workspace_mcp] = configure_mcp(workspace_mcp, python, codex, root, False)
    if install_global:
        default_dest = Path.home() / ".gemini" / "config" / "plugins" / PLUGIN
        dest = (args.dest or default_dest).expanduser().resolve()
        server = Path("server", "codex_async_mcp.py")
        schema = Path("server", "report_schema.json")
        skill = Path("skills", PLUGIN, "SKILL.md")
        plan.update({dest / file: text for file, text in shared.items()})
        plan[dest / server] = portable_server(read_text(workspace / server))
        swarm_board = Path("server", "swarm_board.py")
        if (workspace / swarm_board).is_file():
            plan[dest / swarm_board] = read_text(workspace / swarm_board)
        plan[dest / schema] = read_text(workspace / schema)
        plan[dest / skill] = portable_skill(read_text(workspace / skill))
        for helper in ("myass_store.py", "desktop_review.py", "effort_policy.py", "job_insights.py"):
            plan[dest / "server" / helper] = read_text(workspace / "server" / helper)
        for name in ("product-discovery-design", "product-experience-review", "engineering-knowledge-capture"):
            rel = Path("skills", name, "SKILL.md")
            plan[dest / rel] = read_text(workspace / rel)
        plan[dest / "rules" / "AGENTS.md"] = read_text(workspace / "rules" / "AGENTS.md")
        config = dest / "mcp_config.json"
        plan[config] = configure_mcp(config, python, codex, Path.home(), True)
    return plan


def write_atomic(file: Path, contents: str, *, root: Path | None = None) -> None:
    if root is not None:
        assert_within_root(file, root)
    file.parent.mkdir(parents=True, exist_ok=True)
    if root is not None:
        assert_within_root(file, root)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=file.parent, mode="w", encoding="utf-8", newline="\n", delete=False,
        ) as stream:
            temp = Path(stream.name)
            stream.write(contents)
        temp.replace(file)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("workspace", "global", "all"), default="workspace")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--dest", type=Path, help="Destination plugin directory for --target global")
    parser.add_argument("--python-exe", metavar="PATH")
    parser.add_argument("--codex-exe", metavar="PATH")
    parser.add_argument("--refresh-mcp", action="store_true", help="Refresh the workspace MCP configuration")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing files")
    args = parser.parse_args()
    if args.dest and args.target != "global":
        parser.error("--dest requires --target global")
    try:
        root = args.repo_root.expanduser().resolve()
        plan = build_plan(args, root)
        for file, contents in plan.items():
            exists = file.exists()
            if exists and file.read_bytes() == contents.encode("utf-8"):
                continue
            action = "update" if exists else "create"
            if not args.dry_run:
                write_atomic(file, contents)
            print(f"{'would ' if args.dry_run else ''}{action} {file}")
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
