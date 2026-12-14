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
| `vm_type` | Type a whole string into the VM, then send named keys |
| `vm_watch` | Screenshot and counters twice: is it slow or hung? |
| `vm_safe_boot` | Set or clear Windows Safe Mode, then restart |
| `vm_mount` | Mount a stopped VM disk read-only and read Windows files |
| `win_exec` | Run a command inside Windows through the QEMU agent |
| `net_find` | Find the IP of a VM: agent, lease, then ARP |
| `vm_do` | Run any `vm.sh` action on the second PC in one call |
| `vm_look` | State, counters and a saved screenshot in one call |

`remote-fs`, desktop of the second PC:

| Tool | What it does |
|---|---|
| `desktop_screenshot` | Save the Linux desktop as a PNG on this PC |
| `desktop_type` | Type text into the focused window (needs ydotool or wtype) |
| `open_terminal` | Open a terminal window there and run one command in it |

`desktop_screenshot` works on KDE Wayland. The server sets `XDG_RUNTIME_DIR`,
`WAYLAND_DISPLAY`, `DBUS_SESSION_BUS_ADDRESS` and `QT_QPA_PLATFORM` itself,
because an SSH session starts without them. `desktop_type` needs `ydotool` or
`wtype`. Install them if they are missing:

```bash
sudo pacman -S --needed ydotool wtype
```

All commands run through `bash -lc`, so bash syntax works even when the login
shell on that PC is fish.

`vm_key` sends one press per word. Words joined by `+` go down together. Names
are Linux key names without the `KEY_` prefix, so `ENTER`, `DOWN`, `F10`,
`LEFTCTRL`, `DELETE`.

`vm_type` types a full string in one call, with a short gap between presses:
letters, digits and the usual symbols, `\n` for Enter and `\t` for Tab. It
sends the whole string in one SSH call, so a 20 character password takes about
a second. Add `keys` to press extra keys after the text, for example
`keys="ENTER"`.

`vm_watch` takes a screenshot and the disk and CPU counters, waits, then takes
them again. It then says which one is true: working, repainting only, or hung.
A hung Windows burns CPU with a still screen and no disk writes.

`vm_safe_boot name=win11` sets Safe Mode in the boot record and restarts, so one
call is enough. `vm_safe_boot name=win11 enable=false` clears it again. Both
need the QEMU guest agent running in Windows.

`win_exec name=win11 command="ver"` runs one command through the QEMU guest
agent. It needs no login and no network. `vm_safe_boot` uses it too.

`vm_mount` mounts the disk of a stopped VM on CachyOS, read-only, and reads the
files inside. `vm_mount name=win11` mounts and lists the disk root,
`vm_mount name=win11 path="Windows/System32/LogFiles/Srt/SrtTrail.txt"` prints
one file, and `vm_mount name=win11 unmount=true` releases it. Start the VM only
after you unmount.

`net_find` asks the guest agent first, then the DHCP lease table, then the ARP
table of the host, and returns the first address it finds.

## 5. Safety notes

- `FS_ROOT` is a hard limit for `local-fs`. Paths outside it are refused, not
  clamped.
- `remote-fs` uses `AutoAddPolicy`, so it trusts a new host key on first
  connect. For a machine you do not control, pin the key instead.
- Put the password in `SSH_PASSWORD` in the local config only. Do not paste it
  into a chat or commit it. A key file is better than a password.
- The second PC needs an SSH server: `sudo pacman -S openssh; sudo systemctl
  enable --now sshd` on CachyOS, or the "OpenSSH Server" feature on Windows.
- Root tools run as root when the SSH user has passwordless sudo. This PC
  already does: `sky` has `(ALL) NOPASSWD: ALL`, so `root_check` answers
  `root` and no password is stored anywhere.
- `service_action`, `journal_tail`, `kernel_log`, `vm_log` and `root_check` use
  the `SUDO` prefix. It is `sudo -n`, which never asks. A missing right fails
  at once and never hangs.
- If sudo ever starts asking for a password, set `SUDO_PASSWORD` in the server
  env. The server then uses `sudo -S` and feeds the password on stdin, so it
  works and the password does not show in `ps`. Remove it again once
  passwordless sudo is back.

## 6. Full tool list

`remote-fs` has 71 tools. One SSH connection stays open and every tool shares
it, so a call costs about 40 ms instead of about one second.

Every VM action also lives in one shell helper on the second PC,
`~/mcp-fs/vm.sh`. Two tools drive it, so you do not need a new script on the
app machine for each step:

| Tool | What it does |
|---|---|
| `vm_do` | Run one helper action: `vm_do action="help"`, `vm_do action="watch" args=["win11i","6"]` |
| `vm_look` | State, screen hash, disk and CPU in one call, and save the PNG here |
| `vm_send` | Type one line and press Enter in one call (never split those two) |
| `vm_click` | Click a point in guest pixels; the screen size is read from a fresh shot |
| `vm_boot` | Set the boot order (`hd` or `cdrom`), restart, wait |
| `vm_agent` | Is the QEMU guest agent answering? Prints the install path if not |
| `vm_bg` | Start long work in the background and return a job id |
| `vm_job` | Running or finished, plus the last log lines |
| `vm_deps` | Which host tools the helper needs, and which are missing |
| `vm_toolkit` | Our detection check: host and VM XML, scored OK/WARN/FAIL (`docs/TOOLKIT.md`) |

The helper actions: `help`, `list`, `state`, `shot`, `watch`, `type`, `keys`,
`start`, `stop`, `reset`, `net`, `exec`, `safe`, `mount`, `umount`, `log`,
`send`, `click`, `boot`, `agent`, `bg`, `job`, `deps`.
Every way a step broke in the 14 Dec session, and the call that fixes it, is in
`docs/VM-HICCUPS.md`.
`vm.sh help` prints them all with the VM list, so the file carries its own
instructions. The VM tools in `server.py` (`vm_key`, `vm_type`, `vm_watch`,
`win_exec`, `vm_safe_boot`, `vm_mount`, `net_find`) call `vm.sh`, so there is
one implementation and one keymap, not two. You can also run it by hand on
that PC:

```bash
~/mcp-fs/vm.sh help
~/mcp-fs/vm.sh watch win11i 6
~/mcp-fs/vm.sh type win11i 'hello'
```

| Group | Tools |
|---|---|
| Files | `remote_who`, `remote_list`, `remote_read`, `remote_write`, `remote_mkdir`, `remote_download`, `remote_upload`, `file_type`, `remote_tree`, `find_files`, `grep_files` |
| Shell | `remote_run`, `batch`, `root_check` |
| System | `sys_info`, `disk_usage`, `cpu_load`, `mem_info`, `gpu_info`, `net_info`, `users_sessions`, `processes`, `kernel_log` |
| Services | `services_running`, `service_status`, `service_action`, `journal_tail` |
| Packages | `pkgs_installed`, `pkg_info`, `pkg_search` |
| Virtual machines | `vm_state`, `vm_info`, `vm_screenshot`, `vm_key`, `vm_action`, `vm_log`, `vm_dumpxml`, `vm_define` |
| Desktop | `desktop_screenshot`, `desktop_type`, `notify`, `clipboard_get`, `clipboard_set`, `open_terminal` |
| Konsole | `konsole_sessions`, `konsole_enable_dbus`, `konsole_run`, `konsole_exec`, `konsole_send`, `konsole_read`, `konsole_tabs`, `konsole_tab_new`, `konsole_tab_focus`, `konsole_tab_close`, `konsole_restart` |

`batch` takes a list of commands and returns every output in one call. Use it
when you want many facts at once.

### Konsole: one window, many tabs

The server starts one Konsole window of its own (`mcp-shell`) with the default
profile, so the title reads `~ : fish - Konsole` on this PC. It never types into
a window that you use. The window is cached in `~/.cache/mcp-konsole.pid` and
`~/.cache/mcp-konsole.svc`.

- `konsole_exec command tab=1` types a command into tab 1 of that window and
  returns the output with the exit code. The shell is fish or bash, detected per
  tab, so `$status` and `$?` both give the right code.
- `konsole_tab_new title=work` opens a new tab in the same window.
- `konsole_tabs` shows every tab: number, title and shell.
- `konsole_tab_focus tab=2` makes that tab active.
- `konsole_tab_close tab=2` sends `exit` to that tab.
- `konsole_restart` restarts the whole window (tabs are lost).

Each tab keeps its own folder, variables and running programs, so one tab can
sit in a build folder while another watches a log.

Konsole blocks its DBus API by default. Call `konsole_enable_dbus` once, then
close every Konsole window and open one again. `konsole_run` types a command
into a live session, `konsole_send` types raw text, `konsole_read` returns the
visible text.
