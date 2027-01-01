"""Patch safety gate: an LLM candidate is inspected before it ever runs.

Passing tests is evidence, not proof, and candidate code executes during
the test run — so a candidate must clear this static gate first:

- parses as Python;
- no process/network/native escape hatches (subprocess, socket, ctypes,
  os.system/exec/spawn, eval/exec/compile/__import__, dunder escapes);
- no file writes or deletes (a repair fixes logic, it does not touch disk);
- bounded size relative to the original (reviewable diff, not a rewrite);
- preserves every top-level function/class name the original exposed.

A rejected candidate is never written to disk and never executed; the
violations are fed back to the LLM for the next attempt. This is a
denylist, not a sandbox — the Sprite isolation and human review remain
the outer layers, and the README says so.
"""
from __future__ import annotations

import ast

DENIED_IMPORTS = {
    "subprocess", "socket", "ctypes", "multiprocessing", "pty",
    "importlib", "runpy", "code", "codeop", "webbrowser",
}
DENIED_CALLS = {"eval", "exec", "compile", "__import__", "input"}
DENIED_ATTRS = {
    # os / shutil escape + destruction
    "system", "popen", "execv", "execve", "execl", "execle", "execlp",
    "spawnl", "spawnv", "spawnlp", "spawnvp", "fork", "kill", "killpg",
    "remove", "unlink", "rmdir", "removedirs", "rmtree",
    # dunder escapes
    "__subclasses__", "__globals__", "__builtins__", "__code__",
    "__closure__", "__getattribute__",
}
WRITE_MODES = ("w", "a", "x", "+")


def _top_level_names(tree: ast.Module) -> set:
    return {n.name for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                              ast.ClassDef))}


def check_candidate(original: str, candidate: str) -> list:
    """Return a list of safety violations; empty means the gate passes."""
    violations = []
    try:
        tree = ast.parse(candidate)
    except SyntaxError as exc:
        return [f"syntax error: {exc.msg} (line {exc.lineno})"]
    try:
        orig_tree = ast.parse(original)
    except SyntaxError:
        orig_tree = None

    if len(candidate) > max(3 * len(original), len(original) + 4000):
        violations.append(
            f"candidate too large ({len(candidate)} chars vs original "
            f"{len(original)}); repairs must stay reviewable")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in DENIED_IMPORTS:
                    violations.append(f"denied import: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] in DENIED_IMPORTS:
                violations.append(f"denied import: from {node.module}")
        elif isinstance(node, ast.Attribute):
            if node.attr in DENIED_ATTRS:
                violations.append(f"denied attribute access: .{node.attr}")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in DENIED_CALLS:
                violations.append(f"denied call: {func.id}()")
            if isinstance(func, ast.Name) and func.id == "open":
                mode = ""
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                    mode = str(node.args[1].value)
                for kw in node.keywords:
                    if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                        mode = str(kw.value.value)
                if any(m in mode for m in WRITE_MODES):
                    violations.append(f"denied file write: open(..., {mode!r})")

    if orig_tree is not None:
        missing = _top_level_names(orig_tree) - _top_level_names(tree)
        if missing:
            violations.append(
                "candidate deletes public names: " + ", ".join(sorted(missing)))
    return sorted(set(violations))
