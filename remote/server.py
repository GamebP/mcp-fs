"""Tools for a second PC over SSH, exposed to MCP (stdio).

Set SSH_HOST and SSH_USER. Then one of:
  SSH_KEY=<path to private key>      or      SSH_PASSWORD=<password>
Optional: SSH_PORT (default 22).

Everything runs through `bash -lc`, so bash syntax works even when the login
shell on that PC is fish. Graphical tools set the KDE Wayland session env
themselves, because an SSH session starts without it.
"""

from __future__ import annotations

import os
import shlex
import stat
import threading
import time
from pathlib import Path

import paramiko
from mcp.server.mcpserver import MCPServer

HOST = os.environ.get("SSH_HOST", "")
PORT = int(os.environ.get("SSH_PORT", "22"))
USER = os.environ.get("SSH_USER", "")
KEY = os.environ.get("SSH_KEY", "")
PASSWORD = os.environ.get("SSH_PASSWORD", "")
VIRSH = "virsh -c qemu:///system"
SUDO = "sudo -n "

mcp = MCPServer("remote-fs")


# ---------- plumbing ----------
#
# One SSH connection is kept open and shared by every tool. A fresh handshake
# per call cost about a second; reuse costs about 50 ms.

_CLIENT: paramiko.SSHClient | None = None
_FTP: paramiko.SFTPClient | None = None
_CLIENT_LOCK = threading.Lock()


def _client() -> paramiko.SSHClient:
    global _CLIENT
    if not HOST or not USER:
        raise RuntimeError("set SSH_HOST and SSH_USER in the server env")
    with _CLIENT_LOCK:
        if _CLIENT is not None:
            t = _CLIENT.get_transport()
            if t is not None and t.is_active():
                return _CLIENT
            try:
                _CLIENT.close()
            except Exception:
                pass
            _CLIENT = None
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
        c.get_transport().set_keepalive(30)
        _CLIENT = c
        return c


def _sftp() -> paramiko.SFTPClient:
    global _FTP
    c = _client()
    if _FTP is not None and _FTP.get_channel().active:
        return _FTP
    _FTP = c.open_sftp()
    return _FTP


def _run(cmd: str, timeout: int = 90) -> tuple[int, str]:
    c = _client()
    _in, out, err = c.exec_command(cmd, timeout=timeout)
    text = out.read(4 << 20).decode("utf-8", "replace")
    bad = err.read(4 << 20).decode("utf-8", "replace")
    return out.channel.recv_exit_status(), (text + bad)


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

KONSOLE = 'S=$(qdbus6 2>/dev/null | grep -m1 org.kde.konsole | tr -d " "); '
KONSOLE_CFG = (
    'kwriteconfig6 --file konsolerc --group KonsoleWindow '
    '--key EnableSecuritySensitiveDBusAPI true 2>/dev/null; '
)
DENIED_HINT = (
    "\nKonsole blocks its DBus API by default. The setting is now written, but "
    "Konsole reads it only at startup: close every Konsole window and open one again."
)


def _download(remote: str, local_path: str) -> str:
    local = Path(os.path.expanduser(local_path))
    local.parent.mkdir(parents=True, exist_ok=True)
    _sftp().get(remote, str(local))
    return f"saved {local} ({local.stat().st_size} bytes)"


def _upload(local_path: str, remote: str) -> str:
    local = Path(os.path.expanduser(local_path))
    _sftp().put(str(local), remote)
    return f"uploaded {local_path} -> {remote}"


# ---------- identity and files ----------


@mcp.tool()
def remote_who() -> str:
    """Show which PC this server talks to."""
    return f"{USER}@{HOST}:{PORT}"


@mcp.tool()
def remote_list(path: str = ".") -> str:
    """List one folder on the second PC."""
    rows = []
    for a in sorted(_sftp().listdir_attr(path), key=lambda x: x.filename.lower()):
        kind = "d" if stat.S_ISDIR(a.st_mode or 0) else "f"
        rows.append(f"{kind} {a.st_size:>12} {a.filename}")
    return "\n".join(rows[:500]) or "(empty)"


@mcp.tool()
def remote_read(path: str, max_kb: int = 64) -> str:
    """Read a text file on the second PC."""
    limit = min(max(max_kb, 1), 256) * 1024
    with _sftp().open(path, "rb") as f:
        return f.read(limit).decode("utf-8", "replace")


@mcp.tool()
def remote_write(path: str, content: str) -> str:
    """Write a text file on the second PC and make its parent folders."""
    s = _sftp()
    parent = str(Path(path).parent)
    try:
        s.stat(parent)
    except IOError:
        s.mkdir(parent)
    with s.open(path, "wb") as f:
        f.write(content.encode("utf-8"))
    return f"wrote {len(content)} chars to {path}"


@mcp.tool()
def remote_download(remote_path: str, local_path: str) -> str:
    """Copy a file from the second PC to this PC."""
    return _download(remote_path, local_path)


@mcp.tool()
def remote_upload(local_path: str, remote_path: str) -> str:
    """Copy a file from this PC to the second PC."""
    return _upload(local_path, remote_path)


@mcp.tool()
def remote_mkdir(path: str) -> str:
    """Make one folder on the second PC."""
    code, out = _bash(f"mkdir -p {shlex.quote(path)}")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def file_type(path: str) -> str:
    """Type, size, owner, mode and date for one path."""
    q = shlex.quote(path)
    code, out = _bash(f"file -b {q}; stat -c 'size=%s mode=%a owner=%U:%G date=%y' {q}")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def remote_tree(path: str = ".", depth: int = 2) -> str:
    """Show a folder tree to a depth. Starts with type, f or d."""
    q = shlex.quote(path)
    d = max(1, min(depth, 6))
    code, out = _bash(f"find {q} -maxdepth {d} -printf '%y %p\\n' 2>/dev/null | head -300")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def find_files(pattern: str, path: str = "/home", limit: int = 100) -> str:
    """Find files by name pattern below a folder."""
    q = shlex.quote(path)
    p = shlex.quote(pattern)
    n = max(1, min(limit, 500))
    code, out = _bash(f"timeout 30 find {q} -iname {p} 2>/dev/null | head -n {n}")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def grep_files(needle: str, path: str = "/home", name_glob: str = "*", limit: int = 60) -> str:
    """Search text files below a folder for a literal string."""
    q = shlex.quote(path)
    g = shlex.quote(name_glob)
    n = shlex.quote(needle)
    code, out = _bash(
        f"timeout 30 grep -rIn --include={g} -- {n} {q} 2>/dev/null | head -n {max(1, min(limit, 400))}"
    )
    return f"exit={code}\n{out.strip()}"


# ---------- shell ----------


@mcp.tool()
def remote_run(command: str, max_kb: int = 32) -> str:
    """Run one bash command on the second PC and return its output."""
    code, out = _bash(command, timeout=300)
    limit = min(max(max_kb, 1), 256) * 1024
    return f"exit={code}\n{out[:limit]}"


@mcp.tool()
def batch(commands: list[str], timeout_s: int = 120) -> str:
    """Run several bash commands in one call. Returns each output under its number.

    Use this instead of many separate calls: one SSH channel, one round trip.
    """
    parts = []
    for i, cmd in enumerate(commands, 1):
        code, text = _bash(cmd, max(5, min(timeout_s, 300)))
        body = text.strip()
        if len(body) > 8000:
            body = body[:8000] + "\n...(cut)"
        parts.append(f"### {i}. {cmd}\nexit={code}\n{body}")
    return "\n\n".join(parts)


# ---------- system information ----------


@mcp.tool()
def sys_info() -> str:
    """One block: OS, kernel, uptime, CPU, memory, GPU and disks."""
    cmd = (
        'echo "== os"; head -3 /etc/os-release; '
        'echo "== kernel"; uname -a; '
        'echo "== uptime"; uptime -p; uptime -s; '
        'echo "== cpu"; lscpu | grep -E "Model name|^CPU\\(s\\)|Thread|Core|Socket"; '
        'echo "== memory"; free -h | head -2; '
        'echo "== gpu"; lspci | grep -Ei "vga|3d|display"; '
        'echo "== disks"; lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINT | head -20'
    )
    code, out = _bash(cmd)
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def disk_usage(path: str = "/") -> str:
    """Free space for a path, then the biggest folders inside it."""
    q = shlex.quote(path)
    code, out = _bash(f"df -h {q}; echo; timeout 30 du -h --max-depth=1 {q} 2>/dev/null | sort -h | tail -15")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def cpu_load() -> str:
    """Load average and the top CPU processes."""
    code, out = _bash("uptime; echo; ps -eo pid,pcpu,pmem,comm --sort=-pcpu | head -12")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def mem_info() -> str:
    """Memory use and the top memory processes."""
    code, out = _bash("free -h; echo; ps -eo pid,pmem,rss,comm --sort=-pmem | head -12")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def gpu_info() -> str:
    """Graphics cards and their drivers. Also nvidia-smi when it exists."""
    code, out = _bash(
        "lspci -nnk | grep -A3 -Ei 'vga|3d|display'; "
        "echo; command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv || echo 'no nvidia-smi'"
    )
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def net_info() -> str:
    """Interfaces, routes, listening ports and DNS."""
    code, out = _bash(
        "ip -br a; echo; ip r | head -10; echo; ss -tlnp 2>/dev/null | head -20; "
        "echo; grep nameserver /etc/resolv.conf 2>/dev/null | head -3"
    )
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def users_sessions() -> str:
    """Logged in users and their sessions."""
    code, out = _bash("who; echo; loginctl list-sessions --no-legend; echo; w -h")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def processes(filter_text: str = "", limit: int = 20) -> str:
    """Processes, newest list. Give text to filter the command line."""
    n = max(1, min(limit, 200))
    if filter_text:
        f = shlex.quote(filter_text)
        cmd = f"ps aux | head -1; ps aux | grep -v grep | grep -i -- {f} | head -n {n}"
    else:
        cmd = f"ps aux --sort=-%cpu | head -n {n + 1}"
    code, out = _bash(cmd)
    return f"exit={code}\n{out.strip()}"


# ---------- services and logs ----------


@mcp.tool()
def services_running() -> str:
    """Every running system service, one name per line."""
    code, out = _bash(
        "systemctl list-units --type=service --state=running --no-pager --no-legend | awk '{print $1}' | sort"
    )
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def service_status(name: str) -> str:
    """State, last lines and main PID of one service."""
    code, out = _bash(f"systemctl status {shlex.quote(name)} --no-pager -l | head -25")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def service_action(name: str, action: str) -> str:
    """start, stop, restart, enable or disable one service. Needs sudo rights."""
    allowed = {"start", "stop", "restart", "enable", "disable", "reload"}
    if action not in allowed:
        return f"action must be one of: {', '.join(sorted(allowed))}"
    n = shlex.quote(name)
    code, out = _bash(f"{SUDO}systemctl {action} {n}; systemctl is-active {n}")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def journal_tail(unit: str = "", lines: int = 60) -> str:
    """Last journal lines. Give a unit name, or leave it empty for everything."""
    n = max(1, min(lines, 500))
    if unit:
        cmd = f"{SUDO}journalctl -u {shlex.quote(unit)} -n {n} --no-pager"
    else:
        cmd = f"{SUDO}journalctl -n {n} --no-pager"
    code, out = _bash(cmd, 60)
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def kernel_log(lines: int = 80) -> str:
    """Last kernel messages. Useful after a GPU or KVM problem."""
    n = max(1, min(lines, 300))
    code, out = _bash(f"{SUDO}journalctl -k -n {n} --no-pager", 60)
    return f"exit={code}\n{out.strip()}"


# ---------- packages ----------


@mcp.tool()
def pkgs_installed(filter_text: str = "") -> str:
    """Installed packages. Give text to filter the list."""
    if filter_text:
        cmd = f"pacman -Q | grep -i -- {shlex.quote(filter_text)} | head -200"
    else:
        cmd = "pacman -Q | head -200"
    code, out = _bash(cmd)
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def pkg_info(name: str) -> str:
    """Details for one installed package."""
    code, out = _bash(f"pacman -Qi {shlex.quote(name)} | head -30")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def pkg_search(term: str) -> str:
    """Search the package lists for a term."""
    code, out = _bash(f"pacman -Ss {shlex.quote(term)} | head -40")
    return f"exit={code}\n{out.strip()}"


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


@mcp.tool()
def vm_log(name: str, lines: int = 40) -> str:
    """Last lines of the QEMU log for one VM. Needs sudo rights."""
    n = max(1, min(lines, 300))
    code, out = _bash(f"{SUDO}tail -n {n} /var/log/libvirt/qemu/{shlex.quote(name)}.log", 40)
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def vm_dumpxml(name: str) -> str:
    """Full XML of one VM."""
    code, out = _run(f"{VIRSH} dumpxml {shlex.quote(name)}")
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def vm_define(xml_path: str) -> str:
    """Define or update a VM from an XML file on that PC."""
    code, out = _run(f"{VIRSH} define {shlex.quote(xml_path)}")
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
        SESSION_ENV
        + f"if command -v ydotool >/dev/null; then ydotool type -- {shlex.quote(text)}; "
        + f"elif command -v wtype >/dev/null; then wtype {shlex.quote(text)}; "
        + f"elif command -v xdotool >/dev/null; then xdotool type --delay 25 -- {shlex.quote(text)}; "
        + "else echo 'no typing tool: install ydotool or wtype' >&2; exit 1; fi"
    )
    code, out = _bash(cmd, 60)
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def notify(title: str, body: str = "") -> str:
    """Show a desktop notification on the second PC."""
    code, out = _bash(
        SESSION_ENV + f"notify-send {shlex.quote(title)} {shlex.quote(body)}", 30
    )
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def clipboard_get() -> str:
    """Read the clipboard of the second PC."""
    code, out = _bash(
        SESSION_ENV + "qdbus6 org.kde.klipper /klipper getClipboardContents 2>/dev/null "
        "|| echo 'klipper not running'",
        30,
    )
    return f"exit={code}\n{out}"
@mcp.tool()
def clipboard_set(text: str) -> str:
    """Write text to the clipboard of the second PC."""
    code, out = _bash(
        SESSION_ENV
        + f"qdbus6 org.kde.klipper /klipper setClipboardContents {shlex.quote(text)} 2>&1 "
        + "|| echo 'klipper not running'",
        30,
    )
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def open_terminal(command: str = "") -> str:
    """Open a Konsole window on the second PC and run one command inside it."""
    inner = shlex.quote(command or "bash")
    cmd = (
        SESSION_ENV
        + "for t in konsole gnome-terminal alacritty kitty xterm; do "
        + "if command -v $t >/dev/null; then "
        + "case $t in "
        + f"konsole) nohup setsid konsole -e bash -lc {inner} >/dev/null 2>&1 & echo \"opened $t\"; exit 0;; "
        + f"gnome-terminal) nohup setsid gnome-terminal -- bash -lc {inner} >/dev/null 2>&1 & echo \"opened $t\"; exit 0;; "
        + f"*) nohup setsid $t -e bash -lc {inner} >/dev/null 2>&1 & echo \"opened $t\"; exit 0;; "
        + "esac; fi; done; echo 'no terminal found' >&2; exit 1"
    )
    code, out = _bash(cmd, 40)
    return f"exit={code}\n{out.strip()}"


# ---------- Konsole through DBus ----------


@mcp.tool()
def konsole_enable_dbus() -> str:
    """Allow the Konsole DBus API to run and type commands. Needs one restart of Konsole."""
    code, out = _bash(SESSION_ENV + KONSOLE_CFG + "grep -A2 KonsoleWindow ~/.config/konsolerc | head -4", 30)
    return f"exit={code}\n{out.strip()}\nClose every Konsole window and open it again."


@mcp.tool()
def konsole_sessions() -> str:
    """List the tabs of the Konsole window this server owns. Same as konsole_tabs."""
    return konsole_tabs()


@mcp.tool()
def konsole_run(command: str, tab: str = "1") -> str:
    """Type a command into one tab of the owned Konsole window. No output."""
    cmd = (
        f'qdbus6 "$SVC" /Sessions/{shlex.quote(tab)} org.kde.konsole.Session.runCommand '
        f'{shlex.quote(command)} && echo "ran in tab {tab}"'
    )
    code, out = _owned(cmd, 30)
    if "AccessDenied" in out or "Security sensitive" in out:
        return out.strip() + DENIED_HINT
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def konsole_send(text: str, tab: str = "1") -> str:
    """Type raw text into one tab of the owned Konsole window, without Enter."""
    cmd = (
        f'qdbus6 "$SVC" /Sessions/{shlex.quote(tab)} org.kde.konsole.Session.sendText '
        f'{shlex.quote(text)} && echo "sent to tab {tab}"'
    )
    code, out = _owned(cmd, 30)
    if "AccessDenied" in out or "Security sensitive" in out:
        return out.strip() + DENIED_HINT
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def konsole_read(tab: str = "1", lines: int = 40) -> str:
    """Read the visible text of one tab of the owned Konsole window."""
    n = max(1, min(lines, 400))
    cmd = (
        f'qdbus6 "$SVC" /Sessions/{shlex.quote(tab)} org.kde.konsole.Session.getAllDisplayedText '
        f'| tail -n {n}'
    )
    code, out = _owned(cmd, 30)
    return f"exit={code}\n{out}"


# ---------- Konsole round trip ----------
#
# One Konsole window belongs to this server (konsole --separate --title mcp-shell).
# It starts with the default profile shell, so the title reads "~ : fish - Konsole".
# Work is split over tabs inside that one window, never over extra windows and
# never over a window that Gelar is working in. The process id and DBus name are
# cached in ~/.cache/mcp-konsole.{pid,svc}, keyed to the process id we started.

OWN_TITLE = "mcp-shell"

_OWN_WINDOW = '''
SVC_FILE="$HOME/.cache/mcp-konsole.svc"
PID_FILE="$HOME/.cache/mcp-konsole.pid"
S=""
if [ "$FRESH" != 1 ] && [ -s "$SVC_FILE" ] && [ -s "$PID_FILE" ]; then
  S=$(cat "$SVC_FILE" 2>/dev/null)
  P=$(cat "$PID_FILE" 2>/dev/null)
  if ps -p "$P" >/dev/null 2>&1; then
    qdbus6 "$S" 2>/dev/null | tr -d " " | grep -q "^/Sessions/[0-9]" || S=""
  else
    S=""
  fi
fi
if [ -z "$S" ]; then
  if [ -s "$PID_FILE" ]; then
    OLD=$(cat "$PID_FILE" 2>/dev/null)
    case "$OLD" in ""|*[!0-9]*) ;; *) kill "$OLD" 2>/dev/null; sleep 0.5 ;; esac
  fi
  konsole --separate --title __TITLE__ >/dev/null 2>&1 &
  P=$!
  echo "$P" > "$PID_FILE"
  S="org.kde.konsole-$P"
  echo "$S" > "$SVC_FILE"
fi
for i in $(seq 1 60); do
  qdbus6 "$S" 2>/dev/null | tr -d " " | grep -q "^/Sessions/[0-9]" && break
  sleep 0.25
done
echo "$S"
'''


OWN_PROLOGUE = 'SVC=$(\n' + _OWN_WINDOW.replace("__TITLE__", OWN_TITLE) + '\n)\n'


def _owned(script: str, timeout: int = 60) -> tuple[int, str]:
    return _bash(SESSION_ENV + KONSOLE_CFG + "FRESH=0\n" + OWN_PROLOGUE + script, timeout)


@mcp.tool()
def konsole_restart() -> str:
    """Restart the Konsole window this server owns. Tabs in it are lost."""
    code, out = _bash(
        SESSION_ENV + KONSOLE_CFG + "FRESH=1\n" + OWN_PROLOGUE + 'echo "window on $SVC"', 90
    )
    return f"exit={code}\n{out.strip()}"


@mcp.tool()
def konsole_tabs() -> str:
    """List the tabs of the Konsole window this server owns."""
    cmd = (
        'CUR=$(qdbus6 "$SVC" /Windows/1 org.kde.konsole.Window.currentSession 2>/dev/null)\n'
        'for n in $(qdbus6 "$SVC" /Windows/1 org.kde.konsole.Window.sessionList 2>/dev/null); do\n'
        '  T=$(qdbus6 "$SVC" /Sessions/$n org.kde.konsole.Session.title 1 2>/dev/null)\n'
        '  PID=$(qdbus6 "$SVC" /Sessions/$n org.kde.konsole.Session.foregroundProcessId 2>/dev/null)\n'
        '  SH=$(ps -o comm= -p "$PID" 2>/dev/null)\n'
        '  M=" "; [ "$n" = "$CUR" ] && M="*"\n'
        '  echo "$M tab $n | $T | shell=$SH"\n'
        'done'
    )
    code, out = _owned(cmd, 60)
    if not out.strip():
        return "no tabs"
    return out.strip()


@mcp.tool()
def konsole_tab_new(title: str = "", profile: str = "", directory: str = "") -> str:
    """Open a new tab in the owned Konsole window. Returns its number."""
    args = ' '.join(shlex.quote(a) for a in (profile, directory) if a)
    cmd = (
        f'NEW=$(qdbus6 "$SVC" /Windows/1 org.kde.konsole.Window.newSession {args} 2>&1)\n'
        'case "$NEW" in ""|*rror*|*Invalid*) echo "could not open a tab: $NEW"; exit 1 ;; esac\n'
        'sleep 0.5\n'
        f'TITLE={shlex.quote(title)}\n'
        'if [ -n "$TITLE" ]; then\n'
        '  qdbus6 "$SVC" /Sessions/$NEW org.kde.konsole.Session.setTitle 1 "$TITLE" >/dev/null 2>&1\n'
        '  qdbus6 "$SVC" /Sessions/$NEW org.kde.konsole.Session.setTitle 0 "$TITLE" >/dev/null 2>&1\n'
        'fi\n'
        'echo "tab=$NEW"\n'
        'qdbus6 "$SVC" /Sessions/$NEW org.kde.konsole.Session.title 1 2>/dev/null'
    )
    code, out = _owned(cmd, 60)
    return out.strip()


@mcp.tool()
def konsole_tab_focus(tab: str = "1") -> str:
    """Make one tab of the owned Konsole window the active tab."""
    cmd = (
        f'qdbus6 "$SVC" /Windows/1 org.kde.konsole.Window.setCurrentSession {shlex.quote(tab)} '
        f'&& echo "tab {tab} is active"'
    )
    code, out = _owned(cmd, 60)
    return out.strip()


@mcp.tool()
def konsole_tab_close(tab: str = "2") -> str:
    """Close one tab of the owned Konsole window by sending exit to it."""
    cmd = (
        f'qdbus6 "$SVC" /Sessions/{shlex.quote(tab)} org.kde.konsole.Session.runCommand exit '
        f'&& echo "closed tab {tab}"'
    )
    code, out = _owned(cmd, 60)
    return out.strip()


@mcp.tool()
def konsole_exec(command: str, tab: str = "1", wait_s: int = 12) -> str:
    """Run a command in one tab of the owned Konsole window and return its output.

    The window and the tabs belong to this server. Nothing is typed into Gelar's
    own Konsole windows. Use konsole_tab_new to put other work in another tab.
    """
    tag = f"{int(time.time() * 1000) % 1_000_000}"
    begin, end = f"__MCP_B__{tag}", f"__MCP_E__{tag}"
    loops = max(8, min(wait_s, 60) * 4)
    t = shlex.quote(tab)
    cmd = (
        f'T={t}\n'
        f'MCMD={shlex.quote(command)}\n'
        f'PID=$(qdbus6 "$SVC" /Sessions/$T org.kde.konsole.Session.foregroundProcessId 2>/dev/null)\n'
        'SH=$(ps -o comm= -p "$PID" 2>/dev/null | tr -d " ")\n'
        'RC=\'$?\'; case "$SH" in *fish*) RC=\'$status\' ;; esac\n'
        f'FULL="clear; echo {begin}; $MCMD; echo {end} $RC"\n'
        'qdbus6 "$SVC" /Sessions/$T org.kde.konsole.Session.runCommand "$FULL" >/dev/null 2>&1 '
        '|| { echo "no tab $T in $SVC"; exit 1; }\n'
        'TXT=""\n'
        f'for i in $(seq 1 {loops}); do\n'
        '  sleep 0.25\n'
        '  TXT=$(qdbus6 "$SVC" /Sessions/$T org.kde.konsole.Session.getAllDisplayedText 2>&1)\n'
        f'  case "$TXT" in *{end}*) break ;; esac\n'
        'done\n'
        'echo "$TXT"'
    )
    code, out = _owned(cmd, max(15, min(wait_s, 60)) + 40)
    if "AccessDenied" in out or "Security sensitive" in out:
        return out.strip() + DENIED_HINT
    if end not in out:
        return "no answer captured\n" + out[-1500:]
    body = out.split(begin, 1)[-1].split(end, 1)[0]
    tail = out.split(end, 1)[1].strip().splitlines()
    return f"tab={tab} exit={(tail[0] if tail else '?')}\n{body.strip()}"


if __name__ == "__main__":
    mcp.run()
