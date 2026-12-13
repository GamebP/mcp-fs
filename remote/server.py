"""Tools for a second PC over SSH, exposed to MCP (stdio).

Set SSH_HOST and SSH_USER. Then one of:
  SSH_KEY=<path to private key>      or      SSH_PASSWORD=<password>
Optional: SSH_PORT (default 22).

The vm_* tools need libvirt access on that PC. Being in the `libvirt` group is
enough; no root is needed for screenshot, send-key, list and state.
"""

from __future__ import annotations

import os
import shlex
import stat
from pathlib import Path

import paramiko
from mcp.server.mcpserver import MCPServer

HOST = os.environ.get("SSH_HOST", "")
PORT = int(os.environ.get("SSH_PORT", "22"))
USER = os.environ.get("SSH_USER", "")
KEY = os.environ.get("SSH_KEY", "")
PASSWORD = os.environ.get("SSH_PASSWORD", "")
VIRSH = "virsh -c qemu:///system"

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


def _run(cmd: str, timeout: int = 90) -> tuple[int, str]:
    c = _connect()
    try:
        _in, out, err = c.exec_command(cmd, timeout=timeout)
        text = out.read(4 << 20).decode("utf-8", "replace")
        bad = err.read(4 << 20).decode("utf-8", "replace")
        return out.channel.recv_exit_status(), (text + bad)
    finally:
        c.close()


def _bash(cmd: str, timeout: int = 90) -> tuple[int, str]:
    """Run a bash command. The login shell on that PC may be fish, so be explicit."""
    return _run(f"bash -lc {shlex.quote(cmd)}", timeout)


# Graphical session env for KDE on Wayland. Needed when we come in over SSH.
SESSION_ENV = (
    'export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"; '
    'if [ -z "$WAYLAND_DISPLAY" ]; then '
    'W=$(ls "$XDG_RUNTIME_DIR" 2>/dev/null | grep -m1 -E "^wayland-[0-9]+$"); '
    'export WAYLAND_DISPLAY="$W"; fi; '
    'export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"; '
    'export QT_QPA_PLATFORM=wayland; '
)


def _download(remote: str, local_path: str) -> str:
    c, s = _sftp()
    try:
        local = Path(os.path.expanduser(local_path))
        local.parent.mkdir(parents=True, exist_ok=True)
        s.get(remote, str(local))
    finally:
        s.close()
        c.close()
    return f"saved {local} ({Path(os.path.expanduser(local_path)).stat().st_size} bytes)"


# ---------- files ----------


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
    return _download(remote_path, local_path)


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


# ---------- shell ----------


@mcp.tool()
def remote_run(command: str, max_kb: int = 32) -> str:
    """Run one bash command on the second PC and return its output."""
    code, out = _bash(command, timeout=300)
    limit = min(max(max_kb, 1), 256) * 1024
    return f"exit={code}\n{out[:limit]}"


# ---------- virtual machines ----------


@mcp.tool()
def vm_state() -> str:
    """List every VM and its state."""
    code, out = _run(f"{VIRSH} list --all")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def vm_info(name: str) -> str:
    """State, memory and CPU count for one VM."""
    code, out = _run(f"{VIRSH} dominfo {shlex.quote(name)}")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def vm_screenshot(name: str, local_path: str) -> str:
    """Capture a VM screen to a PNG on this PC. Works in firmware and recovery."""
    remote = f"/tmp/{name}-shot.png"
    code, out = _run(f"{VIRSH} screenshot {shlex.quote(name)} {shlex.quote(remote)}")
    if code != 0 or "saved" not in out.lower():
        return f"failed: {out.strip()}"
    return _download(remote, local_path)


@mcp.tool()
def vm_key(name: str, keys: str) -> str:
    """Send keys to a VM.

    Space separates presses, plus sends them together:
      'ENTER'  'DOWN DOWN ENTER'  'LEFTCTRL LEFTALT DELETE'  'F10'
    """
    sent = []
    for press in keys.split():
        names = []
        for k in press.split("+"):
            k = k.strip().upper()
            names.append(k if k.startswith("KEY_") else "KEY_" + k)
        code, out = _run(f"{VIRSH} send-key {shlex.quote(name)} " + " ".join(shlex.quote(n) for n in names))
        if code != 0:
            return f"failed on {press}: {out.strip()}"
        sent.append(press)
    return "sent: " + ", ".join(sent)


@mcp.tool()
def vm_action(name: str, action: str) -> str:
    """Start, shut down, destroy, reboot or reset one VM."""
    allowed = {"start", "shutdown", "destroy", "reboot", "reset", "suspend", "resume"}
    if action not in allowed:
        return f"action must be one of: {', '.join(sorted(allowed))}"
    code, out = _run(f"{VIRSH} {action} {shlex.quote(name)}")
    return f"exit={code}\n{out.strip()}"


# ---------- desktop of the second PC ----------


@mcp.tool()
def desktop_screenshot(local_path: str) -> str:
    """Capture the desktop of the second PC to a PNG on this PC (KDE on Wayland)."""
    remote = "/tmp/desk-shot.png"
    cmd = (
        SESSION_ENV
        + f"rm -f {remote}; "
        + f"timeout 25 spectacle -b -n -f -o {remote} >/dev/null 2>&1 "
        + f"|| timeout 20 grim {remote} >/dev/null 2>&1 "
        + f"|| DISPLAY=:0 timeout 20 scrot {remote} >/dev/null 2>&1; "
        + f"sleep 4; test -s {remote} && echo ok"
    )
    code, out = _bash(cmd, 70)
    if "ok" not in out:
        return f"no screenshot: {out.strip()[:300]}"
    return _download(remote, local_path)


@mcp.tool()
def desktop_type(text: str) -> str:
    """Type text into the focused window of the second PC."""
    cmd = (
        f"if command -v ydotool >/dev/null; then ydotool type -- {shlex.quote(text)}; "
        f"elif command -v wtype >/dev/null; then wtype {shlex.quote(text)}; "
        f"elif command -v xdotool >/dev/null; then xdotool type --delay 25 -- {shlex.quote(text)}; "
        f"else echo 'no typing tool: install ydotool or wtype' >&2; exit 1; fi"
    )
    code, out = _bash(cmd, 60)
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def open_terminal(command: str) -> str:
    """Open a terminal window on the second PC and run one command inside it."""
    inner = shlex.quote(command)
    cmd = (
        SESSION_ENV
        + f"for t in konsole gnome-terminal alacritty kitty xterm; do "
        f"if command -v $t >/dev/null; then "
        f"case $t in "
        f"konsole) nohup setsid konsole -e bash -lc {inner} >/dev/null 2>&1 & echo \"opened $t\"; exit 0;; "
        f"gnome-terminal) nohup setsid gnome-terminal -- bash -lc {inner} >/dev/null 2>&1 & echo \"opened $t\"; exit 0;; "
        f"*) nohup setsid $t -e bash -lc {inner} >/dev/null 2>&1 & echo \"opened $t\"; exit 0;; "
        f"esac; fi; done; echo 'no terminal found' >&2; exit 1"
    )
    code, out = _bash(cmd, 40)
    return f"exit={code}\n{out.strip()}"


if __name__ == "__main__":
    mcp.run()
