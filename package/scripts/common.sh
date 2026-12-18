# Shared helpers for package scripts (sourced). Scripts run as the package user.
PKG="ShareSyncScheduler"
VAR="/var/packages/$PKG/var"
CONTROL="$VAR/control.json"
STATE="$VAR/state.json"

write_control() {  # $1 = JSON object
  tmp="$VAR/.control.$$"
  printf '%s\n' "$1" > "$tmp" && chmod 0644 "$tmp" && mv -f "$tmp" "$CONTROL"
}

daemon_fresh() {  # state.json updated within 3 ticks and daemon not exited
  /usr/bin/python3 -I -c '
import json, sys, time
try:
    s = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(1)
ok = time.time() - s.get("updated_epoch", 0) < 3 * s.get("tick_seconds", 30) and not s.get("clean_exit")
sys.exit(0 if ok else 1)' "$STATE"
}

wait_stopped() {  # wait up to 30 s for the daemon to report it released and idled
  i=0
  while [ $i -lt 30 ]; do
    daemon_fresh || return 0   # no live daemon: nothing to wait for
    /usr/bin/python3 -I -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("stopped") else 1)' "$STATE" 2>/dev/null && return 0
    sleep 1; i=$((i + 1))
  done
  return 0
}
