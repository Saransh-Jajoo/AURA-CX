"""Scan tracked Python sources for direct LLM provider SDK imports."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_ROOT.parent

_ALLOW_HTTPX = frozenset(
    {
        "services/ai_providers.py",
        "services/social_monitor.py",
    }
)
_ALLOWED_MODULES = frozenset({"services/llm_gateway.py", "services/ai_providers.py"})
_FORBIDDEN_ROOT_IMPORTS = frozenset({"httpx", "google.generativeai", "openai", "anthropic"})
_SKIP_PREFIXES = ("tests/", "alembic/")
_SKIP_DIRS = (".venv", "node_modules", "site-packages")


def _rel(path: Path) -> str:
    return path.relative_to(_BACKEND_ROOT).as_posix()


def tracked_python_files(*, extra_paths: list[Path] | None = None) -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "backend"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    paths: list[Path] = []
    for line in result.stdout.splitlines():
        line = line.strip().replace("\\", "/")
        if not line.endswith(".py"):
            continue
        if not line.replace("\\", "/").startswith("backend/"):
            continue
        line = line.replace("\\", "/")
        path = _REPO_ROOT / line
        if not path.is_file():
            continue
        rel = path.relative_to(_BACKEND_ROOT).as_posix()
        if any(rel.startswith(p) for p in _SKIP_PREFIXES):
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        paths.append(path)
    for extra in extra_paths or []:
        if extra.is_file() and extra.suffix == ".py":
            paths.append(extra.resolve())
    return paths


def find_forbidden_provider_imports(*, extra_paths: list[Path] | None = None) -> list[str]:
    offenders: list[str] = []
    for path in tracked_python_files(extra_paths=extra_paths):
        rel = _rel(path)
        if rel in _ALLOW_HTTPX or rel in _ALLOWED_MODULES:
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        tree = ast.parse(source, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in _FORBIDDEN_ROOT_IMPORTS:
                        offenders.append(f"{rel}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in _FORBIDDEN_ROOT_IMPORTS:
                    offenders.append(f"{rel}: from {node.module}")
    return offenders