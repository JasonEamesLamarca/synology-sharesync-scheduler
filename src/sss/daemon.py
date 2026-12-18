"""The root daemon: tick loop, state files, event log, notifications.

Runs as root, started by a DSM Task Scheduler boot-up task (DSM 7 refuses
run-as root for manually installed packages; spec §8). The package itself
runs as the unprivileged package user and talks to this daemon only through
files in the var dir:

  config.json   written by the UI, read here (validated again here)
  control.json  written by package scripts: {"stop_requested": bool, "exit": bool}
  state.json    written here, read by the UI and the status script
  engine.json   written here: which connections the app paused
  events.log    JSON lines, written here
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional

from . import __version__
from .config import ConfigError, default_config, load_config
from .engine import Engine, atomic_write_json, load_state, save_state
from .fsutil import open_append_regular, read_regular
from .mechanisms import ConnectionMechanism, PackageMechanism
from .presence import PresenceMonitor, ping

DEFAULT_VAR = "/var/packages/ShareSyncScheduler/var"
LOCK_PATH = "/run/ShareSyncScheduler.lock"  # root-owned dir, not the package var dir


def acquire_lock(path: str) -> int:
    """Exclusive single-instance lock; never truncates, never follows a symlink."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise
    return fd
NOTIFY_INTERVAL = 3600


class EventLog:
    def __init__(self, path: str, max_bytes: int = 1024 * 1024, keep: int = 3):
        self.path, self.max_bytes, self.keep = path, max_bytes, keep

    def _rotate(self) -> None:
        for i in range(self.keep - 1, 0, -1):
            src = f"{self.path}.{i}"
            if os.path.exists(src):
                os.replace(src, f"{self.path}.{i + 1}")
        os.replace(self.path, f"{self.path}.1")

    def write(self, event: dict) -> None:
        line = json.dumps(event, sort_keys=True) + "\n"
        if os.path.isfile(self.path) and not os.path.islink(self.path) \
                and os.path.getsize(self.path) + len(line) > self.max_bytes:
            self._rotate()
        fd = open_append_regular(self.path)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(line)

    def tail(self, n: int) -> List[dict]:
        try:
            lines = read_regular(self.path, limit=8 * 1024 * 1024).decode("utf-8", "replace").splitlines()[-n:]
        except OSError:
            return []
        out = []
        for l in lines:
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
        return out


def dsm_notify(message: str) -> None:
    try:
        subprocess.run(["/usr/syno/bin/synodsmnotify", "-c", "SYNO.SDS.ShareSyncScheduler",
                        "@administrators", "ShareSync Scheduler", message],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def default_mechanism_factory(name: str, argv_prefix: Optional[List[str]] = None):
    if name == "package":
        return PackageMechanism(argv_prefix=argv_prefix)
    return ConnectionMechanism(argv_prefix=argv_prefix)


class Daemon:
    def __init__(self, var_dir: str, mechanism_factory: Callable[[str], object] = default_mechanism_factory,
                 notifier: Callable[[str], None] = dsm_notify, probe=ping,
                 clock: Callable[[], float] = time.time, mono: Callable[[], float] = time.monotonic,
                 now_fn: Callable[[], datetime] = datetime.now):
        # Resolve /var/packages/<pkg>/var -> /volume1/@appdata/<pkg> once: DSM
        # recreates the link during an upgrade, and a missing link must not be
        # read as "package uninstalled".
        self.var = os.path.realpath(var_dir)
        self._factory = mechanism_factory
        self._notify = notifier
        self._clock = clock
        self._now = now_fn
        self.log = EventLog(os.path.join(self.var, "events.log"))
        self.config = default_config()
        self.config_error: Optional[str] = None
        self._config_mtime: Optional[float] = None
        self.monitor = PresenceMonitor([], probe=probe, clock=mono)
        self.engine = Engine(None, load_state(self._p("engine.json")), clock=clock, log=self._event)
        self._mechanism_name: Optional[str] = None
        self._last_notified: Dict[str, float] = {}
        self.stopped = False
        self.should_exit = False
        self.upgrade_pending = False
        self._status: List[dict] = []
        self._control_mtime = self._mtime("control.json")

    def _p(self, name: str) -> str:
        return os.path.join(self.var, name)

    def _event(self, e: dict) -> None:
        e = dict(e)
        e["ts"] = self._now().isoformat(timespec="seconds")
        self.log.write(e)
        if e.get("level") == "error":
            last = self._last_notified.get(e["msg"])
            if last is None or self._clock() - last >= NOTIFY_INTERVAL:
                self._last_notified[e["msg"]] = self._clock()
                self._notify(e["msg"])

    def _read_json(self, name: str) -> dict:
        try:
            d = json.loads(read_regular(self._p(name)).decode("utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _mtime(self, name: str) -> Optional[float]:
        try:
            return os.lstat(self._p(name)).st_mtime
        except OSError:
            return None

    def control_changed(self) -> bool:
        """True once per change of control.json or a new restart.request."""
        m = self._mtime("control.json")
        changed = m != self._control_mtime or os.path.lexists(self._p("restart.request"))
        self._control_mtime = m
        return changed

    def _reload_config(self) -> None:
        path = self._p("config.json")
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = None
        if mtime == self._config_mtime and self._mechanism_name is not None:
            return
        self._config_mtime = mtime
        try:
            new = load_config(path)
        except (ConfigError, OSError) as e:
            self.config_error = str(e)
            self._event({"level": "error", "msg": f"config not applied: {e}"})
            if self._mechanism_name is None:
                self._set_mechanism(self.config.mechanism)
            return
        self.config_error = None
        if self.config.mechanism != new.mechanism and self._mechanism_name is not None:
            self._event({"level": "warning",
                         "msg": f"mechanism changed from {self.config.mechanism} to {new.mechanism}"})
        self.config = new
        self.monitor.set_targets(new.targets)
        self._set_mechanism(new.mechanism)

    def _set_mechanism(self, name: str) -> None:
        if name != self._mechanism_name:
            self.engine.mechanism = self._factory(name)
            self._mechanism_name = name

    def _write_state(self, clean_exit: bool = False) -> None:
        atomic_write_json(self._p("state.json"), {
            "updated_at": self._now().isoformat(timespec="seconds"),
            "updated_epoch": self._clock(),
            "pid": os.getpid(),
            "version": __version__,
            "upgrade_pending": self.upgrade_pending,
            "clean_exit": clean_exit,
            "stopped": self.stopped,
            "enabled": self.config.enabled,
            "mechanism": self.config.mechanism,
            "tick_seconds": self.config.tick_seconds,
            "config_error": self.config_error,
            "status": self._status,
            "presence": self.monitor.states(),
            "presence_errors": {k: v for k, v in self.monitor.last_errors.items() if v},
        })

    def startup(self) -> None:
        prev = self._read_json("state.json")
        if prev and prev.get("clean_exit") is False:
            msg = "ShareSync Scheduler restarted after an unexpected exit"
            self._event({"level": "warning", "msg": msg})
            self._notify(msg)
        if os.path.lexists(self._p("restart.request")):
            os.unlink(self._p("restart.request"))  # we were just started from a fresh copy
        self._event({"level": "info", "msg": "daemon started"})
        self._reload_config()
        self._write_state()

    def step(self) -> None:
        self._reload_config()
        control = self._read_json("control.json")
        if os.path.lexists(self._p("restart.request")):
            # Dropped by postupgrade. This service runs from a root-owned copy
            # made by the boot task, so it must not load the package-owned code
            # itself: ask the admin to re-run the boot task.
            os.unlink(self._p("restart.request"))
            self.upgrade_pending = True
            msg = ("ShareSync Scheduler was upgraded. In Control Panel > Task Scheduler, "
                   "run 'ShareSync Scheduler service' to activate the new version.")
            self._event({"level": "warning", "msg": msg})
            self._notify(msg)
        if control.get("stop_requested"):
            if not self.stopped:
                if self.config.resume_on_stop:
                    self.engine.release_all()
                    save_state(self._p("engine.json"), self.engine.state)
                self.stopped = True
                self._status = []
                self._event({"level": "info", "msg": "package stopped; scheduler idle"})
            if control.get("exit"):
                self.should_exit = True
            self._write_state()
            return
        if self.stopped:
            self.stopped = False
            self._event({"level": "info", "msg": "package started; scheduler active"})
        presence = self.monitor.poll()
        for tid, old, new in self.monitor.changes():
            word = {True: "online", False: "offline", None: "unknown"}[new]
            err = self.monitor.last_errors.get(tid)
            self._event({"level": "info", "msg": f"target {tid} is {word}" + (f" ({err})" if err else "")})
        self._status = self.engine.tick(self.config, presence, self._now())
        save_state(self._p("engine.json"), self.engine.state)
        self._write_state()

    def shutdown(self) -> None:
        self._event({"level": "info", "msg": "daemon exiting"})
        self._write_state(clean_exit=True)

    def run(self, stop_event: threading.Event) -> None:
        self.startup()
        while not stop_event.is_set() and not self.should_exit:
            if not os.path.isdir(self.var):
                break  # package uninstalled
            try:
                self.step()
            except Exception as e:  # keep the daemon alive; report
                self._event({"level": "error", "msg": f"internal error: {e.__class__.__name__}: {e}"})
            # Sleep until the next tick, but wake within ~1 s when the package
            # scripts change control.json (stop/uninstall wait on us).
            deadline = time.monotonic() + self.config.tick_seconds
            while not stop_event.is_set() and time.monotonic() < deadline:
                if self.control_changed():
                    break
                stop_event.wait(1)
        if os.path.isdir(self.var):
            self.shutdown()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="sss-daemon")
    ap.add_argument("--var-dir", default=DEFAULT_VAR)
    ap.add_argument("--once", action="store_true", help="run one tick and exit")
    ap.add_argument("--dev-sudo", action="store_true", help="prefix Synology tools with 'sudo -n' (testing only)")
    args = ap.parse_args(argv)
    prefix = ["sudo", "-n"] if args.dev_sudo else None
    if not os.path.isdir(args.var_dir):
        print(f"sss-daemon: {args.var_dir} missing (package not installed?)", file=sys.stderr)
        return 1
    lock_path = LOCK_PATH if args.var_dir == DEFAULT_VAR else os.path.join(args.var_dir, ".dev.lock")
    try:
        lock = acquire_lock(lock_path)
    except OSError:
        print("sss-daemon: already running", file=sys.stderr)
        return 1
    d = Daemon(args.var_dir, mechanism_factory=lambda n: default_mechanism_factory(n, prefix))
    if args.once:
        d.startup()
        d.step()
        d.shutdown()
        return 0
    stop = threading.Event()
    # SIGTERM comes from systemd at shutdown (or a manual kill): exit without
    # resuming, so a reboot does not start ShareSync (spec §7).
    signal.signal(signal.SIGTERM, lambda s, f: stop.set())
    signal.signal(signal.SIGINT, lambda s, f: stop.set())
    d.run(stop)
    os.close(lock)
    return 0


if __name__ == "__main__":
    sys.exit(main())
