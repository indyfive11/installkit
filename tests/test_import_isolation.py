"""INVARIANT: installkit imports ONLY the stdlib (plus itself) — never a consuming app.

installkit is vendored into each consumer (gabagent, voice-agent, …) at a pinned SHA; a stray
`from gabagent…` / `from voice_agent…` would make it un-vendorable and break repo separation. This test
IS the enforcement grep.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import installkit

_PKG_DIR = Path(installkit.__file__).parent
_STDLIB = set(getattr(sys, "stdlib_module_names", set()))
_ALLOWED_ROOTS = _STDLIB | {"installkit"}
# App packages installkit must never reach into (belt-and-braces over the stdlib-only check below).
_FORBIDDEN_APPS = {"gabagent", "voice_agent", "voice-agent"}


def _module_files():
    return sorted(_PKG_DIR.rglob("*.py"))


def test_installkit_has_module_files():
    assert _module_files(), "installkit should contain .py modules"


def test_no_consuming_app_import_anywhere():
    """No installkit module may import a consuming app (contract is one-directional)."""
    offenders = []
    for f in _module_files():
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.split(".")[0] in _FORBIDDEN_APPS:
                        offenders.append(f"{f.name}: import {a.name}")
            elif isinstance(node, ast.ImportFrom):
                if (node.module or "").split(".")[0] in _FORBIDDEN_APPS:
                    offenders.append(f"{f.name}: from {node.module} import …")
    assert not offenders, "installkit must never import a consuming app:\n" + "\n".join(offenders)


def test_all_imports_are_stdlib_or_self():
    """Every top-level import root must be stdlib or installkit itself — no third-party deps by design."""
    offenders = []
    for f in _module_files():
        for node in ast.walk(ast.parse(f.read_text())):
            roots = []
            if isinstance(node, ast.Import):
                roots = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:  # relative import within installkit — fine
                    continue
                roots = [(node.module or "").split(".")[0]]
            for r in roots:
                if r and r not in _ALLOWED_ROOTS:
                    offenders.append(f"{f.name}: {r}")
    assert not offenders, "installkit may only import stdlib/itself; found:\n" + "\n".join(offenders)
