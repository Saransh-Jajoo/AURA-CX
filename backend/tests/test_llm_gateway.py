"""LLM gateway boundary: tracked-source import guard."""

from __future__ import annotations

from pathlib import Path

import pytest

from services.llm_import_guard import find_forbidden_provider_imports

_BACKEND = Path(__file__).resolve().parents[1]


def test_no_provider_sdk_imports_outside_gateway_stack():
    offenders = find_forbidden_provider_imports()
    assert not offenders, "Direct provider SDK imports:\n" + "\n".join(offenders)


def test_import_guard_detects_temporary_violating_file(tmp_path):
    probe = _BACKEND / "services" / "_guard_probe_violation.py"
    probe.write_text("import openai\n", encoding="utf-8")
    try:
        offenders = find_forbidden_provider_imports(extra_paths=[probe])
        assert any("_guard_probe_violation" in line for line in offenders)
    finally:
        probe.unlink(missing_ok=True)