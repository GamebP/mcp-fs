"""File tools for a second PC over SSH/SFTP, exposed to MCP (stdio).

Set SSH_HOST and SSH_USER. Then one of:
  SSH_KEY=<path to private key>      or      SSH_PASSWORD=<password>
Optional: SSH_PORT (default 22).
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import paramiko
from mcp.server.mcpserver import MCPServer

HOST = os.environ.get("SSH_HOST", "")
PORT = int(os.environ.get("SSH_PORT", "22"))
USER = os.environ.get("SSH_USER", "")
KEY = os.environ.get("SSH_KEY", "")
PASSWORD = os.environ.get("SSH_PASSWORD", "")

mcp = MCPServer("remote-fs")


def _connect() -> paramiko.SSHClient:
    if not HOST or not USER:
        raise RuntimeError("set SSH_HOST and SSH_USER in the server env")
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(
        hostname=HOST,
        port=PORT,
        username=USER,
        key_filename=KEY or None,
        password=PASSWORD or None,
        timeout=15,
    )
    return c


def _sftp():
    c = _connect()
    return c, c.open_sftp()


@mcp.tool()
def remote_who() -> str:
    """Show which PC this server talks to."""
    return f"{USER}@{HOST}:{PORT}"


@mcp.tool()
def remote_list(path: str = ".") -> str:
    """List one folder on the second PC."""
    c, s = _sftp()
    try:
        rows = []
        for a in sorted(s.listdir_attr(path), key=lambda x: x.filename.lower()):
            kind = "d" if stat.S_ISDIR(a.st_mode or 0) else "f"
            rows.append(f"{kind} {a.st_size:>12} {a.filename}")
        return "\n".join(rows[:500]) or "(empty)"
    finally:
        s.close()
        c.close()


@mcp.tool()
def remote_read(path: str, max_kb: int = 64) -> str:
    """Read a text file on the second PC."""
    c, s = _sftp()
    try:
        limit = min(max(max_kb, 1), 256) * 1024
        with s.open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    finally:
        s.close()
        c.close()


@mcp.tool()
def remote_download(remote_path: str, local_path: str) -> str:
    """Copy a file from the second PC to this PC."""
    c, s = _sftp()
    try:
        local = Path(os.path.expanduser(local_path))
        local.parent.mkdir(parents=True, exist_ok=True)
        s.get(remote_path, str(local))
        return f"downloaded {remote_path} -> {local}"
    finally:
        s.close()
        c.close()


@mcp.tool()
def remote_upload(local_path: str, remote_path: str) -> str:
    """Copy a file from this PC to the second PC."""
    c, s = _sftp()
    try:
        local = Path(os.path.expanduser(local_path))
        s.put(str(local), remote_path)
        return f"uploaded {local} -> {remote_path}"
    finally:
        s.close()
        c.close()


@mcp.tool()
def remote_run(command: str, max_kb: int = 32) -> str:
    """Run one shell command on the second PC and return its output."""
    c = _connect()
    try:
        _in, out, err = c.exec_command(command, timeout=60)
        limit = min(max(max_kb, 1), 256) * 1024
        text = out.read(limit).decode("utf-8", "replace")
        bad = err.read(limit).decode("utf-8", "replace")
        code = out.channel.recv_exit_status()
        return f"exit={code}\n{text}{bad}"
    finally:
        c.close()


if __name__ == "__main__":
    mcp.run()
