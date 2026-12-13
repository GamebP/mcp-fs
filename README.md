# mcp-fs — file tools for the agent

Two small MCP servers, plain Python, no build step. The same files run on
CachyOS and on Windows.

| Folder | What it does |
|---|---|
| `local/server.py` | Read, list, write, find, grep and move files on the **local** disk |
| `remote/server.py` | List, read, download, upload and run commands on a **second PC** over SSH |

## 1. Install

CachyOS:

```bash
sudo pacman -S --needed python python-pip
python -m venv ~/mcp-fs/.venv
~/mcp-fs/.venv/bin/pip install -r requirements.txt
```

Windows (PowerShell or cmd):

```bat
python -m venv %USERPROFILE%\mcp-fs\.venv
%USERPROFILE%\mcp-fs\.venv\Scripts\pip install -r requirements.txt
```

## 2. Run one by hand

Local disk, limited to your home folder:

```bash
FS_ROOT="$HOME" ~/mcp-fs/.venv/bin/python ~/mcp-fs/local/server.py
```

It waits on stdin. That is correct: an MCP client speaks to it on stdin and
stdout. Ctrl+C stops it.

Remote PC:

```bash
SSH_HOST=192.168.1.50 SSH_USER=sky SSH_KEY="$HOME/.ssh/id_ed25519" \
  ~/mcp-fs/.venv/bin/python ~/mcp-fs/remote/server.py
```

## 3. Add it to your MCP client

Copy the two server files and `requirements.txt` to the machine, then add one
entry per server. The block below fits clients that use `mcpServers`; keep the
shape and change the key name if your client uses another one.

```json
{
  "mcpServers": {
    "local-fs": {
      "command": "C:/Users/SkyD/AppData/Local/Programs/Python/Python314/python.exe",
      "args": ["C:/Users/SkyD/Desktop/bypass/mcp-fs/local/server.py"],
      "env": { "FS_ROOT": "C:/Users/SkyD" }
    },
    "remote-fs": {
      "command": "/home/sky/mcp-fs/.venv/bin/python",
      "args": ["/home/sky/mcp-fs/remote/server.py"],
      "env": {
        "SSH_HOST": "192.168.1.50",
        "SSH_USER": "sky",
        "SSH_KEY": "/home/sky/.ssh/id_ed25519"
      }
    }
  }
}
```

Use the absolute path of the Python that has `mcp` installed. On Windows that
is your venv `Scripts\python.exe`, or the system Python if you installed the
packages there.

### Which machine runs which server

A stdio server runs on the machine where the chat app runs, not on the machine
you want to look at.

| You want to see | Run this server | Where |
|---|---|---|
| The disk of the app machine | `local-fs` | on the app machine |
| The disk of another PC | `remote-fs` | on the app machine, pointed at the other PC |

So with the app on Windows and the files on CachyOS, add `remote-fs` on Windows
with `SSH_HOST` set to the CachyOS IP. CachyOS only needs an SSH server:

```bash
sudo pacman -S --needed openssh
sudo systemctl enable --now sshd
ip -4 addr show | grep inet     # note the LAN address
```

If you run the app on CachyOS itself, use `local-fs` there instead, with
`FS_ROOT=/home/sky`.

## 4. Tools you get

`local-fs`: `where`, `info`, `list_dir`, `read_text`, `write_text`, `find`,
`grep_text`, `move`.

`remote-fs`, files: `remote_who`, `remote_list`, `remote_read`,
`remote_download`, `remote_upload`, `remote_run`.

`remote-fs`, virtual machines (needs libvirt access, no root):

| Tool | What it does |
|---|---|
| `vm_state` | List every VM and its state |
| `vm_info` | CPU, memory and state of one VM |
| `vm_screenshot` | Save the VM screen as a PNG on this PC |
| `vm_key` | Send keys: `'ENTER'`, `'DOWN DOWN ENTER'`, `'LEFTCTRL LEFTALT DELETE'` |
| `vm_action` | start, shutdown, destroy, reboot, reset, suspend, resume |

`remote-fs`, desktop of the second PC:

| Tool | What it does |
|---|---|
| `desktop_screenshot` | Save the Linux desktop as a PNG on this PC |
| `desktop_type` | Type text into the focused window (needs ydotool or wtype) |
| `open_terminal` | Open a terminal window there and run one command in it |

`desktop_screenshot` works on KDE Wayland. The server sets `XDG_RUNTIME_DIR`,
`WAYLAND_DISPLAY`, `DBUS_SESSION_BUS_ADDRESS` and `QT_QPA_PLATFORM` itself,
because an SSH session starts without them. `desktop_type` needs `ydotool` or
`wtype`; on CachyOS neither is installed yet:

```bash
sudo pacman -S --needed ydotool wtype
```

All commands run through `bash -lc`, so bash syntax works even when the login
shell on that PC is fish.

`vm_key` sends one press per word. Words joined by `+` go down together. Names
are Linux key names without the `KEY_` prefix, so `ENTER`, `DOWN`, `F10`,
`LEFTCTRL`, `DELETE`.

## 5. Safety notes

- `FS_ROOT` is a hard limit for `local-fs`. Paths outside it are refused, not
  clamped.
- `remote-fs` uses `AutoAddPolicy`, so it trusts a new host key on first
  connect. For a machine you do not control, pin the key instead.
- Put the password in `SSH_PASSWORD` in the local config only. Do not paste it
  into a chat or commit it. A key file is better than a password.
- The second PC needs an SSH server: `sudo pacman -S openssh; sudo systemctl
  enable --now sshd` on CachyOS, or the "OpenSSH Server" feature on Windows.
