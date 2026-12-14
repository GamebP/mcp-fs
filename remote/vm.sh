#!/usr/bin/env bash
# vm.sh - one helper for every VM action on this PC.
#
#   vm.sh help                 this text
#   vm.sh list                 every VM and its state
#   vm.sh state [vm]           state, memory and CPU count of one VM
#   vm.sh shot <vm> [file]     screenshot of the VM screen (default /tmp/<vm>-watch.png)
#   vm.sh watch <vm> [sec]     is it working or stuck? screen, disk and CPU twice
#   vm.sh type <vm> <text> [delay]  type a whole string into the VM
#   vm.sh keys <vm> <keys...>  press named keys: ENTER, TAB, LEFTCTRL+LEFTALT+DELETE
#   vm.sh start|stop|reset <vm>
#   vm.sh net <vm>             find the guest IP: agent, lease, then ARP
#   vm.sh exec <vm> <command>  run one cmd.exe command inside Windows (guest agent)
#   vm.sh safe <vm> on|off [noreboot]  set or clear Windows Safe Mode
#   vm.sh mount <vm> [path]    mount a stopped VM disk read-only and list or read a path
#   vm.sh umount <vm>          release the disk
#   vm.sh send <vm> <text>     type one line and press Enter, atomically
#   vm.sh click <vm> <x> <y> [button]  click a point in guest pixels
#   vm.sh boot <vm> cd|hd [wait]  set boot order, (re)start, wait. Stops a running VM first.
#   vm.sh agent <vm>           is the QEMU guest agent answering?
#   vm.sh bg <command...>      run a long command in the background, print the job id
#   vm.sh job <id>             is that background job running, and its last lines
#   vm.sh deps                 which tools this helper needs, and whether they exist
#   vm.sh toolkit [mode] [vm]  our detection check: host, vm, all, json
#   vm.sh log <vm> [lines]     last lines of the QEMU log
#
# Notes
#   - Every virsh call uses qemu:///system, so no root shell is needed here.
#   - vm.sh mount needs passwordless sudo (qemu-nbd, mount).
#   - vm.sh exec and vm.sh safe need the QEMU guest agent running in Windows.
#   - The guest keeps its screen in /tmp/<vm>-watch.png after watch or shot.

set -uo pipefail

VIRSH="virsh -c qemu:///system"
SHOT_DIR="/tmp"
MOUNT_ROOT="/mnt/mcpvm"

die() { printf 'error: %s\n' "$*" >&2; exit 1; }

need() {
    command -v "$1" >/dev/null 2>&1 || die "$1 is missing on this PC"
}

vm_exists() {
    $VIRSH dominfo "$1" >/dev/null 2>&1
}

is_on() {
    [ "$($VIRSH domstate "$1" 2>/dev/null | head -1)" = "running" ]
}

# ---------- key names ----------

key_for() {
    case "$1" in
        [a-z]) printf 'KEY_%s' "${1^^}" ;;
        [A-Z]) printf 'KEY_LEFTSHIFT KEY_%s' "$1" ;;
        [0-9]) printf 'KEY_%s' "$1" ;;
        ' ') printf 'KEY_SPACE' ;;
        $'\n') printf 'KEY_ENTER' ;;
        $'\t') printf 'KEY_TAB' ;;
        '-') printf 'KEY_MINUS' ;;
        '=') printf 'KEY_EQUAL' ;;
        '.') printf 'KEY_DOT' ;;
        ',') printf 'KEY_COMMA' ;;
        '/') printf 'KEY_SLASH' ;;
        '\') printf 'KEY_BACKSLASH' ;;
        ';') printf 'KEY_SEMICOLON' ;;
        "'") printf 'KEY_APOSTROPHE' ;;
        '[') printf 'KEY_LEFTBRACE' ;;
        ']') printf 'KEY_RIGHTBRACE' ;;
        '`') printf 'KEY_GRAVE' ;;
        '!') printf 'KEY_LEFTSHIFT KEY_1' ;;
        '@') printf 'KEY_LEFTSHIFT KEY_2' ;;
        '#') printf 'KEY_LEFTSHIFT KEY_3' ;;
        '$') printf 'KEY_LEFTSHIFT KEY_4' ;;
        '%') printf 'KEY_LEFTSHIFT KEY_5' ;;
        '^') printf 'KEY_LEFTSHIFT KEY_6' ;;
        '&') printf 'KEY_LEFTSHIFT KEY_7' ;;
        '*') printf 'KEY_LEFTSHIFT KEY_8' ;;
        '(') printf 'KEY_LEFTSHIFT KEY_9' ;;
        ')') printf 'KEY_LEFTSHIFT KEY_0' ;;
        '_') printf 'KEY_LEFTSHIFT KEY_MINUS' ;;
        '+') printf 'KEY_LEFTSHIFT KEY_EQUAL' ;;
        ':') printf 'KEY_LEFTSHIFT KEY_SEMICOLON' ;;
        '"') printf "KEY_LEFTSHIFT KEY_APOSTROPHE" ;;
        '<') printf 'KEY_LEFTSHIFT KEY_COMMA' ;;
        '>') printf 'KEY_LEFTSHIFT KEY_DOT' ;;
        '?') printf 'KEY_LEFTSHIFT KEY_SLASH' ;;
        '{') printf 'KEY_LEFTSHIFT KEY_LEFTBRACE' ;;
        '}') printf 'KEY_LEFTSHIFT KEY_RIGHTBRACE' ;;
        '|') printf 'KEY_LEFTSHIFT KEY_BACKSLASH' ;;
        '~') printf 'KEY_LEFTSHIFT KEY_GRAVE' ;;
        *) return 1 ;;
    esac
}

# ---------- actions ----------

do_help() {
    awk 'NR == 1 {next} /^#/ {sub(/^# ?/, ""); print; next} {exit}' "$0"
    printf '\nVMs on this PC:\n'
    $VIRSH list --all 2>/dev/null | sed 's/^/  /'
}

do_list() {
    $VIRSH list --all
}

do_state() {
    local vm="${1:-}"
    [ -n "$vm" ] || die "give a VM name, see: vm.sh list"
    vm_exists "$vm" || die "no VM called $vm"
    $VIRSH dominfo "$vm" | sed -n '1,8p'
}

do_start() {
    local vm="${1:-}"; [ -n "$vm" ] || die "give a VM name"
    $VIRSH start "$vm"
}

do_stop() {
    local vm="${1:-}"; [ -n "$vm" ] || die "give a VM name"
    $VIRSH destroy "$vm"
}

do_reset() {
    local vm="${1:-}"; [ -n "$vm" ] || die "give a VM name"
    $VIRSH reset "$vm"
}

do_shot() {
    local vm="${1:-}" out="${2:-}"
    [ -n "$vm" ] || die "give a VM name"
    is_on "$vm" || die "$vm is not running, so it has no screen"
    [ -n "$out" ] || out="$SHOT_DIR/$vm-watch.png"
    rm -f "$out"
    $VIRSH screenshot "$vm" "$out" >/dev/null 2>&1
    [ -s "$out" ] || die "no screenshot from $vm"
    printf '%s\n' "$out"
}

do_watch() {
    local vm="${1:-}" sec="${2:-8}"
    local art="/tmp/$vm-watch.png"
    [ -n "$vm" ] || die "give a VM name"
    case "$sec" in '' | *[!0-9]*) die "seconds must be a whole number" ;; esac
    is_on "$vm" || die "$vm is not running, so it has no screen"

    sample() {
        rm -f "$art"
        $VIRSH screenshot "$vm" "$art" >/dev/null 2>&1
        local md5 io cpu
        md5=$(md5sum "$art" 2>/dev/null | cut -d' ' -f1)
        io=$($VIRSH domstats "$vm" --block 2>/dev/null |
             grep -E '\.(rd|wr)\.reqs' | awk -F= '{s+=$2} END{print s+0}')
        cpu=$($VIRSH domstats "$vm" --cpu-total 2>/dev/null |
              grep 'cpu.time' | cut -d= -f2)
        printf '%s %s %s' "${md5:-none}" "${io:-0}" "${cpu:-0}"
    }

    local a b m1 i1 c1 m2 i2 c2 moved disk cpu verdict
    a=$(sample); sleep "$sec"; b=$(sample)
    read -r m1 i1 c1 <<<"$a"
    read -r m2 i2 c2 <<<"$b"
    moved="identical"; [ "$m1" != "$m2" ] && moved="changed"
    disk=$((i2 - i1))
    cpu=$((c2 - c1))

    if [ "$moved" = changed ] && [ "$disk" -gt 0 ]; then
        verdict="working: the screen changes and the disk moves"
    elif [ "$disk" -gt 0 ]; then
        verdict="working: the disk moves, the screen is static"
    elif [ "$moved" = changed ]; then
        verdict="repainting only: the screen changes, the disk is idle"
    elif [ "$cpu" -gt 0 ]; then
        verdict="no change: hung, or a screen that waits for a key press"
    else
        verdict="idle or off"
    fi

    printf 'verdict: %s\n' "$verdict"
    printf 'screen: %s (%s -> %s)\n' "$moved" "${m1:0:8}" "${m2:0:8}"
    printf 'disk: %s requests in %ss\n' "$disk" "$sec"
    printf 'cpu: %s CPU-seconds in %ss\n' "$(awk -v n="$cpu" 'BEGIN{printf "%.1f", n/1e9}')" "$sec"
    printf 'saved: %s\n' "$art"
}

do_type() {
    local vm="${1:-}" text="${2:-}" delay="${3:-0.05}"
    [ -n "$vm" ] || die "give a VM name and the text"
    local i ch g
    for ((i = 0; i < ${#text}; i++)); do
        ch="${text:i:1}"
        g=$(key_for "$ch") || die "cannot type this character: $ch"
        $VIRSH send-key "$vm" $g >/dev/null 2>&1 || die "send-key failed on: $ch"
        sleep "$delay"
    done
    printf 'typed %s\n' "$i"
}

do_keys() {
    local vm="${1:-}"; shift || true
    [ -n "$vm" ] && [ "$#" -gt 0 ] || die "give a VM name and the keys"
    local press part name
    local -a parts names
    for press in "$@"; do
        names=()
        IFS='+' read -r -a parts <<<"$press"
        for part in "${parts[@]}"; do
            name="${part^^}"
            case "$name" in
                SHIFT) name=KEY_LEFTSHIFT ;;
                CTRL | CONTROL) name=KEY_LEFTCTRL ;;
                ALT) name=KEY_LEFTALT ;;
                WIN | META | SUPER) name=KEY_LEFTMETA ;;
                CTRLALT | CTRL+ALT) name=KEY_LEFTCTRL KEY_LEFTALT ;;
                *) [[ "$name" == KEY_* ]] || name="KEY_$name" ;;
            esac
            names+=("$name")
        done
        $VIRSH send-key "$vm" "${names[@]}" >/dev/null 2>&1 || die "send-key failed on: $press"
    done
    printf 'sent %s\n' "$*"
}

do_net() {
    local vm="${1:-}" src out mac=""
    [ -n "$vm" ] || die "give a VM name"
    for src in agent lease arp; do
        out=$($VIRSH domifaddr "$vm" --source "$src" 2>/dev/null)
        if grep -q ipv4 <<<"$out"; then
            printf 'source=%s\n%s\n' "$src" "$out"
            return 0
        fi
    done
    mac=$($VIRSH domiflist "$vm" 2>/dev/null |
          awk '{for (i = 1; i <= NF; i++) if ($i ~ /^([0-9a-f]{2}:){5}[0-9a-f]{2}$/) print $i}' |
          head -1)
    if [ -n "$mac" ]; then
        out=$(ip neigh | grep -i "$mac")
        if [ -n "$out" ]; then
            printf 'source=arp mac=%s\n%s\n' "$mac" "$out"
            return 0
        fi
    fi
    printf 'no address yet (mac=%s).\n' "${mac:-?}"
    printf 'A VM on user-mode networking gets 10.0.2.15 and the host can not reach it.\n'
}

do_exec() {
    local vm="${1:-}"; shift || true
    [ -n "$vm" ] && [ "$#" -gt 0 ] || die "give a VM name and a command"
    need python3
    python3 - "$vm" "$*" <<'PY'
import base64
import json
import subprocess
import sys
import time

vm, cmd = sys.argv[1], sys.argv[2]


def agent(payload):
    out = subprocess.run(
        ["virsh", "-c", "qemu:///system", "qemu-agent-command", vm,
         "--timeout", "20", json.dumps(payload)],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        text = (out.stderr or out.stdout).strip()
        print("guest agent: " + text, file=sys.stderr)
        sys.exit(2)
    return json.loads(out.stdout).get("return", {})


start = agent({"execute": "guest-exec", "arguments": {
    "path": "cmd.exe", "arg": ["/c", cmd], "capture-output": True}})
pid = start.get("pid")
if pid is None:
    print("no pid in the reply", file=sys.stderr)
    sys.exit(2)

for _ in range(120):
    status = agent({"execute": "guest-exec-status", "arguments": {"pid": pid}})
    if status.get("exited"):
        sys.stdout.write(base64.b64decode(status.get("out-data") or "").decode("utf-8", "replace"))
        err = base64.b64decode(status.get("err-data") or "").decode("utf-8", "replace")
        if err:
            sys.stderr.write(err)
        sys.exit(status.get("exitcode", 1))
    time.sleep(0.5)

print("the command did not finish", file=sys.stderr)
sys.exit(3)
PY
}

do_safe() {
    local vm="${1:-}" mode="${2:-on}" restart="${3:-yes}"
    [ -n "$vm" ] || die "give a VM name and on or off"
    if [ "$mode" = on ]; then
        do_exec "$vm" 'bcdedit /set {default} safeboot minimal'
    else
        do_exec "$vm" 'bcdedit /deletevalue {default} safeboot'
    fi || die "bcdedit failed"
    if [ "$restart" = noreboot ]; then
        printf 'safe mode %s, it starts on the next boot\n' "$mode"
        return 0
    fi
    do_exec "$vm" 'shutdown /r /t 5 /f' >/dev/null 2>&1
    printf 'safe mode %s, Windows restarts in 5 seconds\n' "$mode"
}

do_mount() {
    local vm="${1:-}" path="${2:-}" disk nbd part
    [ -n "$vm" ] || die "give a VM name"
    is_on "$vm" && die "stop the VM first: vm.sh stop $vm"
    need qemu-nbd

    disk=$($VIRSH domblklist "$vm" --details 2>/dev/null |
           awk '$2 == "disk" && $4 ~ /^\// {print $4; exit}')
    [ -n "$disk" ] || die "no disk found for $vm"

    nbd=""
    for i in 0 1 2 3 4 5 6 7; do
        if [ -z "$(lsblk -nro NAME "/dev/nbd$i" 2>/dev/null | head -1)" ]; then
            nbd="/dev/nbd$i"
            break
        fi
    done
    [ -n "$nbd" ] || die "no free nbd device"

    sudo -n modprobe nbd max_part=16 || die "modprobe nbd failed"
    sudo -n mkdir -p "$MOUNT_ROOT"
    sudo -n qemu-nbd -r -c "$nbd" "$disk" || die "qemu-nbd failed on $disk"
    sleep 1

    part=""
    for i in 1 2 3 4 5 6 7 8; do
        if sudo -n mount -o ro "${nbd}p$i" "$MOUNT_ROOT" 2>/dev/null; then
            if [ -d "$MOUNT_ROOT/Windows" ]; then
                part="${nbd}p$i"
                break
            fi
            sudo -n umount "$MOUNT_ROOT" 2>/dev/null
        fi
    done
    if [ -z "$part" ]; then
        sudo -n qemu-nbd -d "$nbd" >/dev/null 2>&1
        die "no Windows folder on any partition of $disk"
    fi
    printf '%s %s\n' "$nbd" "$part" >"/tmp/$vm-mount"
    printf 'mounted %s at %s\n' "$part" "$MOUNT_ROOT"

    local rel="${path#/}"
    local target="$MOUNT_ROOT"
    [ -n "$rel" ] && target="$MOUNT_ROOT/$rel"
    if [ -d "$target" ]; then
        ls -la "$target" | head -100
    elif [ -f "$target" ]; then
        head -c 60000 "$target"
    else
        printf 'missing: %s\n' "$target"
    fi
}

do_umount() {
    local vm="${1:-}" state nbd
    [ -n "$vm" ] || die "give a VM name"
    [ -f "/tmp/$vm-mount" ] || die "nothing mounted for $vm"
    read -r nbd _ <"/tmp/$vm-mount"
    sudo -n umount "$MOUNT_ROOT" 2>/dev/null
    sudo -n qemu-nbd -d "$nbd" >/dev/null 2>&1
    sudo -n rmdir "$MOUNT_ROOT" 2>/dev/null
    rm -f "/tmp/$vm-mount"
    printf 'unmounted %s\n' "$vm"
}

do_send() {
    local vm="${1:-}"; shift || true
    [ -n "$vm" ] && [ "$#" -gt 0 ] || die "give a VM name and the text"
    local text="$*"
    do_type "$vm" "$text" >/dev/null || return 1
    $VIRSH send-key "$vm" KEY_ENTER >/dev/null 2>&1 || die "ENTER failed"
    printf 'sent a line (%s chars) to %s\n' "${#text}" "$vm"
}

do_click() {
    local vm="${1:-}" x="${2:-}" y="${3:-}" btn="${4:-left}"
    [ -n "$vm" ] && [ -n "$x" ] && [ -n "$y" ] || die "give: click <vm> <x> <y> [button]"
    case "$x$y" in *[!0-9]*) die "x and y must be whole pixels" ;; esac
    is_on "$vm" || die "$vm is not running"
    need python3
    # Windows only follows a relative PS/2 pointer here. One event of 4 px stays
    # under its acceleration threshold, so the sum of the steps is exact.
    python3 - "$vm" "$x" "$y" "$btn" <<'PY'
import json
import subprocess
import sys
import time

vm, x, y, btn = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
V = ["virsh", "-c", "qemu:///system", "qemu-monitor-command", vm]


def run(payload):
    subprocess.run(V + [payload], capture_output=True, text=True)


for _ in range(3):
    subprocess.run(V + ["--hmp", "mouse_move -4000 -4000"], capture_output=True, text=True)
time.sleep(0.3)

step = 4
events = []
for _ in range(x // step):
    events.append({"type": "rel", "data": {"axis": "x", "value": step}})
for _ in range(y // step):
    events.append({"type": "rel", "data": {"axis": "y", "value": step}})
for _ in range(x % step):
    events.append({"type": "rel", "data": {"axis": "x", "value": 1}})
for _ in range(y % step):
    events.append({"type": "rel", "data": {"axis": "y", "value": 1}})
if events:
    run(json.dumps({"execute": "input-send-event", "arguments": {"events": events}}))
time.sleep(0.4)
run(json.dumps({"execute": "input-send-event", "arguments": {"events": [
    {"type": "btn", "data": {"down": True, "button": btn}},
    {"type": "btn", "data": {"down": False, "button": btn}},
]}}))
print(f"clicked {x},{y} with {len(events)} steps")
PY
}

do_boot() {
    local vm="${1:-}" dev="${2:-cdrom}" pause="${3:-6}" xml
    [ -n "$vm" ] || die "give a VM name and cdrom or hd"
    case "$dev" in
        cd | cdrom) dev=cdrom ;;
        hd | disk) dev=hd ;;
        *) die "boot: cdrom or hd" ;;
    esac
    vm_exists "$vm" || die "no VM called $vm"
    xml="/tmp/$vm-boot.xml"
    $VIRSH dumpxml "$vm" >"$xml" || die "dumpxml failed"
    sed -i "s|<boot dev='[^']*'/>|<boot dev='$dev'/>|" "$xml"
    $VIRSH define "$xml" >/dev/null || die "define failed"
    rm -f "$xml"
    if is_on "$vm"; then
        printf 'warning: %s is running, so it is stopped now (unsaved guest state is lost)\n' "$vm" >&2
        $VIRSH destroy "$vm" >/dev/null 2>&1
        sleep 2
    fi
    $VIRSH start "$vm" >/dev/null || die "start failed"
    sleep "$pause"
    printf 'boot order %s, %s started\n' "$dev" "$vm"
}

do_agent() {
    local vm="${1:-}" out
    [ -n "$vm" ] || die "give a VM name"
    if out=$($VIRSH qemu-agent-command "$vm" '{"execute":"guest-ping"}' --timeout 5 2>&1); then
        printf 'agent is up in %s\n' "$vm"
        return 0
    fi
    printf 'agent is not answering: %s\n' "$out" >&2
    printf 'install it from virtio-win.iso: guest-agent\\qemu-ga-x86_64.msi, then reboot\n' >&2
    return 1
}

do_bg() {
    local id pid
    [ "$#" -gt 0 ] || die "give a command"
    id="job-$(date +%s)-$RANDOM"
    cat >"/tmp/$id.run" <<EOF
#!/usr/bin/env bash
( $* )
rc=\$?
echo "rc=\$rc" >>"/tmp/$id.log"
exit \$rc
EOF
    chmod +x "/tmp/$id.run"
    : >"/tmp/$id.log"
    nohup "/tmp/$id.run" >>"/tmp/$id.log" 2>&1 &
    pid=$!
    printf '%s %s /tmp/%s.log\n' "$id" "$pid" "$id" >"/tmp/$id.info"
    printf 'started %s (pid %s), log /tmp/%s.log\n' "$id" "$pid" "$id"
}

do_job() {
    local id="${1:-}" pid log
    [ -n "$id" ] || die "give a job id"
    [ -f "/tmp/$id.info" ] || die "no job called $id"
    read -r _ pid log <"/tmp/$id.info"
    if kill -0 "$pid" 2>/dev/null; then
        printf 'running (pid %s)\n' "$pid"
    elif grep -q '^rc=' "$log" 2>/dev/null; then
        printf 'finished, %s\n' "$(grep '^rc=' "$log" | tail -1)"
    else
        printf 'finished, no exit code recorded (the job was killed)\n'
    fi
    tail -n 20 "$log" 2>/dev/null
}

do_toolkit() {
    local mode="${1:-all}" vm="${2:-}"
    local script="$HOME/mcp-fs/toolkit.sh"
    [ -f "$script" ] || die "toolkit.sh is not deployed to $script"
    case "$mode" in
        host | vm | all | json) ;;
        *) die "toolkit: use host, vm, all or json" ;;
    esac
    if [ -n "$vm" ]; then
        bash "$script" "$mode" "$vm"
    else
        bash "$script" "$mode"
    fi
}

do_deps() {
    local t
    for t in virsh qemu-nbd qemu-img swtpm python3 file sudo; do
        printf '%-10s %s\n' "$t" "$(command -v "$t" || echo MISSING)"
    done
}

do_log() {
    local vm="${1:-}" lines="${2:-40}"
    [ -n "$vm" ] || die "give a VM name"
    sudo -n tail -n "$lines" "/var/log/libvirt/qemu/$vm.log"
}

# ---------- dispatch ----------

action="${1:-help}"
[ "$#" -gt 0 ] && shift

case "$action" in
    help | -h | --help) do_help ;;
    list) do_list ;;
    state) do_state "$@" ;;
    start) do_start "$@" ;;
    stop) do_stop "$@" ;;
    reset) do_reset "$@" ;;
    shot) do_shot "$@" ;;
    watch) do_watch "$@" ;;
    type) do_type "$@" ;;
    keys) do_keys "$@" ;;
    net) do_net "$@" ;;
    send) do_send "$@" ;;
    click) do_click "$@" ;;
    boot) do_boot "$@" ;;
    agent) do_agent "$@" ;;
    bg) do_bg "$@" ;;
    job) do_job "$@" ;;
    deps) do_deps ;;
    toolkit) do_toolkit "$@" ;;
    exec) do_exec "$@" ;;
    safe) do_safe "$@" ;;
    mount) do_mount "$@" ;;
    umount | unmount) do_umount "$@" ;;
    log) do_log "$@" ;;
    *) die "unknown action: $action. Run: vm.sh help" ;;
esac
