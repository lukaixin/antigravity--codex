"""Local, per-repository Markdown notes. The model never chooses the output path."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from swarm_board import atomic_write, exclusive_lock

KINDS = {"design": "产品设计", "engineering": "工程经验", "review": "桌面验收", "decision": "业务决策"}
SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-)[\w-]{16,}|"
    r"\bbearer\s+[A-Za-z0-9_.-]{8,}|(?:password|api[_-]?key|token|secret|cookie|密码|密钥)"
    r"""['"]?\s*[:=]\s*['"]?[^\s]{4,}|https?://[^/\s:@]+:[^/\s@]+@""", re.I)
RECORD = re.compile(r"(\d{8}T\d{12})-([a-f0-9]{16})-([a-f0-9]{16})\.md")


def base_dir() -> Path:
    raw = os.environ.get("MYASS_ROOT") or ("D:/MyAss" if os.name == "nt" else "")
    if not raw or not Path(raw).is_absolute():
        raise ValueError("MYASS_ROOT must be an absolute local path")
    path = Path(raw)
    if path.resolve() != path or str(path).startswith("\\\\"):
        raise ValueError("MyAss must be a local directory without redirects")
    return path


def project_id(cwd: str) -> str:
    path = Path(cwd)
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("Use the absolute path of the current workspace")
    root = path.resolve()
    home = base_dir()
    if (root in (home, home / "tools", home / "lab")
            or any(root.is_relative_to(home / folder)
                   for folder in ("runtime", "knowledge", "evidence", "verification"))):
        raise ValueError("Use the active project directory, not a MyAss storage or grouping directory")
    # Git worktrees share the same common directory, independent clones do not.
    probe = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
        timeout=8, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env={k: v for k, v in os.environ.items() if k not in {"GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE"}},
    )
    if probe.returncode == 0:
        common = Path(probe.stdout.decode("utf-8").rstrip("\r\n")).resolve()
        root = common.parent if common.name == ".git" else common
    label = re.sub(r"[^\w-]", "-", root.name, flags=re.UNICODE)[:36].strip("-") or "project"
    return f"{label}-{digest(os.path.normcase(str(root)))[:12]}"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def location(section: str, project: str, create: bool) -> Path:
    parent = base_dir()
    for directory in (parent, parent / section, parent / section / project):
        if directory.is_symlink() or directory.is_junction() or directory.resolve() != directory:
            raise ValueError("Unsafe MyAss directory")
        if create:
            directory.mkdir(exist_ok=True)
    return directory


def clean(text: str, limit: int = 3500) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > limit:
        raise ValueError(f"Use nonempty text of at most {limit} characters")
    text = text.replace("\r\n", "\n").strip()
    if SECRET.search(text) or any(ord(char) < 32 and char not in "\n\t" for char in text):
        raise ValueError("Remove secrets or control characters before saving")
    return text


def latest(directory: Path):
    seen = set()
    if not directory.is_dir():
        return
    for path in sorted(directory.glob("*.md"), reverse=True):
        match = RECORD.fullmatch(path.name)
        if not match or match[2] in seen:
            continue
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            continue
        seen.add(match[2])
        yield match[2], match[3], path


def capture(cwd: str, kind: str, title: str, decision: str, evidence: str, limits: str) -> dict:
    if kind not in KINDS:
        raise ValueError("Unknown note category")
    title = clean(title, 100)
    if "\n" in title:
        raise ValueError("Use a one-line title")
    decision, evidence, limits = map(clean, (decision, evidence, limits))
    project = project_id(cwd)
    directory = location("knowledge", project, True)
    subject = digest(kind + "\n" + title.casefold())
    body = f"## 结论与原因\n\n{decision}\n\n## 验证依据\n\n{evidence}\n\n## 适用范围与限制\n\n{limits}\n"
    revision = digest(body)
    with exclusive_lock(directory / ".capture.lock"):
        previous = next(((rev, p) for key, rev, p in latest(directory) if key == subject), None)
        if previous and previous[0] == revision:
            return {"created": False, "id": subject, "project": project, "path": str(previous[1])}
        now = datetime.now().astimezone()
        dest = directory / f"{now:%Y%m%dT%H%M%S%f}-{subject}-{revision}.md"
        if dest.is_symlink() or dest.exists():
            raise ValueError("Note path already in use")
        header = f"# {title}\n\n{KINDS[kind]} · {project} · {now.isoformat(timespec='seconds')}\n\n"
        if previous:
            header += f"[上一版]({previous[1].name})\n\n"
        atomic_write(dest, (header + body).encode("utf-8"))
        return {"created": True, "id": subject, "project": project, "path": str(dest),
                "updated": bool(previous)}


def recall(cwd: str, query: str = "", limit: int = 5) -> dict:
    if not isinstance(query, str) or len(query) > 150 or type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Use a short text query and a limit of 1 to 10")
    project = project_id(cwd)
    directory = location("knowledge", project, False)
    notes = []
    for key, _, path in latest(directory):
        if path.stat().st_size > 48000:
            continue
        text = path.read_text(encoding="utf-8")
        if not SECRET.search(text) and query.strip().casefold() in text.casefold():
            notes.append({"id": key, "path": str(path), "content": text[:4800], "truncated": len(text) > 4800})
            if len(notes) >= limit:
                break
    return {"project": project, "notes": notes}
