"""Sandboxed test execution: candidate code never runs in the real case
folder, with the real environment, or (when the kernel allows) with
network or home-directory access at all.

Layers, strongest first (mode is reported honestly, never upgraded):
1. ``bwrap`` (bubblewrap): user+mount+net+pid namespaces, read-only
   /usr (+/etc), NO /home bound at all, only a throwaway copy of the
   case folder writable at /tmp/work, no network route.
2. ``unshare``: user+net namespace around a throwaway copy — no network,
   but the filesystem is still readable.
3. ``plain``: throwaway copy + scrubbed minimal env + rlimits +
   process-group timeout kill. Still isolated from the original folder
   and from secrets in env, but not a kernel sandbox.

Every mode: case copied to a temp dir (symlinks skipped), minimal env
(no *_KEY/*_TOKEN/*_SECRET/*_PASSWORD, no proxy vars), stdin closed,
CPU/file-size/open-files rlimits, whole process group killed on timeout.
The original case folder is never the cwd, so candidate code cannot
mutate the originals or the test files being used to judge it.

Set SPRITEMEDIC_SANDBOX=off only for local debugging; the mode used is
returned by run_sandboxed() and recorded in incident notes.
"""
from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

IGNORE = shutil.ignore_patterns("__pycache__", ".git", "*.pyc",
                                "patch.diff", "PR_BODY.md", "node_modules")


@dataclass
class SandboxResult:
    ok: bool
    output: str
    mode: str            # bwrap | unshare | plain | off
    returncode: int | None = None


def _minimal_env(work: str) -> dict:
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": work, "TMPDIR": work,
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
        "NODE_NO_WARNINGS": "1", "CI": "1",
    }


def _limits(timeout: int):
    def apply():
        resource.setrlimit(resource.RLIMIT_CPU, (timeout + 5, timeout + 10))
        resource.setrlimit(resource.RLIMIT_FSIZE,
                           (64 * 1024 * 1024, 64 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    return apply


def _bwrap_cmd(cmd: list, copy: Path) -> list | None:
    exe = cmd[0]
    if "/" in exe and not exe.startswith(("/usr/", "/bin/")):
        return None      # interpreter outside /usr would not be bound
    return ["bwrap", "--unshare-all", "--die-with-parent",
            "--ro-bind", "/usr", "/usr",
            "--ro-bind-try", "/usr/local", "/usr/local",
            "--symlink", "usr/bin", "/bin",
            "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64",
            "--ro-bind", "/etc", "/etc",
            "--dev", "/dev", "--tmpfs", "/tmp",
            "--dir", "/tmp/work", "--bind", str(copy), "/tmp/work",
            "--chdir", "/tmp/work", "--"] + cmd


def _run(argv: list, cwd: Path, env: dict, timeout: int):
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, start_new_session=True,
                            preexec_fn=_limits(timeout))
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, _ = proc.communicate()
        return None, (out or "") + f"\ntest run timed out after {timeout}s"


def run_sandboxed(case_dir: Path, cmd: list, timeout: int = 120) -> SandboxResult:
    """Run cmd against a throwaway copy of case_dir, sandboxed."""
    case_dir = Path(case_dir)
    forced = os.environ.get("SPRITEMEDIC_SANDBOX", "auto").lower()
    with tempfile.TemporaryDirectory(prefix="spritemedic-sandbox-") as tmp:
        copy = Path(tmp) / "case"
        shutil.copytree(case_dir, copy, ignore=IGNORE, symlinks=False)
        attempts = []
        if forced in ("auto", "bwrap") and shutil.which("bwrap"):
            wrapped = _bwrap_cmd(cmd, copy)
            if wrapped:
                attempts.append(("bwrap", wrapped, copy, _minimal_env("/tmp/work")))
        if forced in ("auto", "unshare") and shutil.which("unshare"):
            attempts.append(("unshare",
                             ["unshare", "-rn", "--"] + cmd,
                             copy, _minimal_env(str(copy))))
        if forced == "off":
            attempts = [("off", cmd, case_dir, _minimal_env(str(case_dir)))]
        elif forced in ("auto", "plain") or not attempts:
            attempts.append(("plain", cmd, copy, _minimal_env(str(copy))))
        last = None
        for mode, argv, cwd, env in attempts:
            try:
                rc, out = _run(argv, cwd, env, timeout)
            except OSError as exc:
                last = SandboxResult(False, f"sandbox {mode} failed: {exc}", mode)
                continue
            # bwrap/unshare setup failure is not a test result: fall through
            if mode in ("bwrap", "unshare") and rc not in (0, None) and (
                    out.startswith(("bwrap:", "unshare:"))):
                last = SandboxResult(False, out, mode, rc)
                continue
            return SandboxResult(rc == 0, out[-2000:], mode, rc)
        return last or SandboxResult(False, "no sandbox mode available", "plain")
