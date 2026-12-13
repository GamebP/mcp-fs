"""Local file tools over MCP (stdio). Runs on Windows, Linux and macOS.

Set FS_ROOT to the one folder this server may touch. Every path is checked
against it, so the agent can not walk outside.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

ROOT = Path(os.environ.get("FS_ROOT", Path.home())).resolve()

SKIP_SUFFIX = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico",
    ".zip", ".gz", ".xz", ".zst", ".7z", ".rar",
    ".qcow2", ".iso", ".img", ".vmdk",
    ".exe", ".dll", ".so", ".dylib", ".o", ".a",
    ".mp4", ".mkv", ".webm", ".mp3", ".flac",
}

mcp = MCPServer("local-fs")


def _resolve(path: str) -> Path:
    p = Path(os.path.expanduser(path))
    if not p.is_absolute():
        p = ROOT / p
    p = p.resolve()
    if p != ROOT and ROOT not in p.parents:
        raise ValueError(f"path is outside FS_ROOT ({ROOT}): {p}")
    return p


@mcp.tool()
def where() -> str:
    """Show the root folder this server is allowed to touch."""
    return str(ROOT)


@mcp.tool()
def info(path: str) -> str:
    """Type, size and modified time for one path."""
    p = _resolve(path)
    if not p.exists():
        return f"missing: {p}"
    st = p.stat()
    kind = "dir" if p.is_dir() else "file"
    return f"{kind} {st.st_size} bytes mtime={st.st_mtime:.0f} {p}"


@mcp.tool()
def list_dir(path: str = ".") -> str:
    """List one folder. Folders end with a slash."""
    p = _resolve(path)
    if not p.is_dir():
        return f"not a folder: {p}"
    rows = []
    for e in sorted(p.iterdir(), key=lambda x: x.name.lower()):
        try:
            size = e.stat().st_size
        except OSError:
            size = -1
        mark = "d" if e.is_dir() else "f"
        rows.append(f"{mark} {size:>12} {e.name}{'/' if e.is_dir() else ''}")
    return "\n".join(rows[:500]) or "(empty)"


@mcp.tool()
def read_text(path: str, max_kb: int = 64) -> str:
    """Read a text file. Stops at max_kb kilobytes."""
    p = _resolve(path)
    limit = min(max(max_kb, 1), 256) * 1024
    return p.read_bytes()[:limit].decode("utf-8", "replace")


@mcp.tool()
def write_text(path: str, content: str) -> str:
    """Write a text file and make its parent folders."""
    p = _resolve(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"wrote {len(content)} chars to {p}"


@mcp.tool()
def find(name_pattern: str, path: str = ".", limit: int = 100) -> str:
    """Find files by glob name below a folder, for example '*.rs'."""
    p = _resolve(path)
    cap = max(1, min(limit, 500))
    hits = [str(x) for x in p.rglob(name_pattern)][:cap]
    return "\n".join(hits) or "(no match)"


@mcp.tool()
def grep_text(needle: str, path: str = ".", limit: int = 40) -> str:
    """Search text files for a literal string. Skips binaries and big files."""
    p = _resolve(path)
    out: list[str] = []
    for f in p.rglob("*"):
        if len(out) >= limit:
            break
        try:
            if not f.is_file() or f.suffix.lower() in SKIP_SUFFIX:
                continue
            if f.stat().st_size > 4 * 1024 * 1024:
                continue
            for n, line in enumerate(f.read_text("utf-8", "replace").splitlines(), 1):
                if needle in line:
                    out.append(f"{f}:{n}: {line.strip()[:200]}")
                    break
        except OSError:
            continue
    return "\n".join(out) or "(no match)"


@mcp.tool()
def move(src: str, dst: str) -> str:
    """Move or rename a file or folder inside FS_ROOT."""
    a, b = _resolve(src), _resolve(dst)
    b.parent.mkdir(parents=True, exist_ok=True)
    a.replace(b)
    return f"moved {a} -> {b}"


if __name__ == "__main__":
    mcp.run()
