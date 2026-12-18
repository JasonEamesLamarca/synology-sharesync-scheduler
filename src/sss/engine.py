"""Apply decisions to ShareSync, tracking which pauses belong to the app."""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Dict, List, Optional, Set

from .config import Config
from .decide import decide, override_active
from .mechanisms import MechanismError

PACKAGE_WARNING = ("mechanism 'package' stops Synology Drive Server: this stops "
                   "Synology Drive for all Drive clients and the web portal")


@dataclass
class EngineState:
    owned: Set[int] = field(default_factory=set)
    user_hold: Dict[int, str] = field(default_factory=dict)
    last_change: Dict[int, float] = field(default_factory=dict)
    # Key of the manual override whose one-time takeover has been done.
    override_taken: str = ""


def atomic_write_json(path: str, data, mode: int = 0o644) -> None:
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    try:
        os.fchmod(fd, mode)  # on the fd: a swapped path cannot redirect it
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)  # rename replaces a symlink itself, never its target
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def save_state(path: str, st: EngineState) -> None:
    atomic_write_json(path, {
        "owned": sorted(st.owned),
        "user_hold": {str(k): v for k, v in st.user_hold.items()},
        "last_change": {str(k): v for k, v in st.last_change.items()},
        "override_taken": st.override_taken,
    })


def load_state(path: str) -> EngineState:
    """Load ownership state; anything unreadable gives an empty state, so the
    app treats every existing pause as the user's (the safe default)."""
    from .fsutil import read_regular
    if not os.path.lexists(path):
        return EngineState()
    try:
        d = json.loads(read_regular(path).decode("utf-8"))
        return EngineState(
            owned={int(x) for x in d.get("owned", [])},
            user_hold={int(k): str(v) for k, v in d.get("user_hold", {}).items()},
            last_change={int(k): float(v) for k, v in d.get("last_change", {}).items()},
            override_taken=str(d.get("override_taken", "")),
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return EngineState()


class Engine:
    def __init__(self, mechanism, state: EngineState, clock: Callable[[], float] = time.time,
                 log: Callable[[dict], None] = lambda e: None):
        self.mechanism = mechanism
        self.state = state
        self._clock = clock
        self._log = log

    def _event(self, level: str, msg: str, **kw) -> None:
        e = {"level": level, "msg": msg}
        e.update(kw)
        self._log(e)

    def _hold_ok(self, conn_id: int, config: Config) -> bool:
        last = self.state.last_change.get(conn_id)
        return last is None or self._clock() - last >= config.min_hold_seconds

    def tick(self, config: Config, presence: Dict[str, Optional[bool]], now: datetime) -> List[dict]:
        try:
            conns = self.mechanism.list()
        except MechanismError as e:
            self._event("error", f"could not read ShareSync state: {e}")
            return []
        st = self.state
        out = []
        # Pressing an override button is the user's instruction to the app: once per
        # override, the app takes over connections paused by hand (and drops any
        # "user resumed" hold). Later hand changes are respected again (A1).
        takeover = False
        if config.enabled and override_active(config, now):
            o = config.override
            key = f"{o.state}|{o.until}"
            if key != st.override_taken:
                st.override_taken = key
                takeover = True
        for c in conns:
            d = decide(c.id, config, presence, now)
            row = {"id": c.id, "name": c.name, "paused": c.paused, "desired": d.state,
                   "reason": d.reason, "owned": c.id in st.owned}
            out.append(row)
            if not config.enabled:
                row["reason"] = "monitor only: " + d.reason
                continue
            if takeover:
                st.user_hold.pop(c.id, None)
                if c.paused and c.id not in st.owned:
                    st.owned.add(c.id)
                    row["owned"] = True
                    self._event("info", f"took over {c.name} for the manual override", conn=c.id)
            # Reconcile with changes made outside the app.
            if c.id in st.owned and not c.paused:
                st.owned.discard(c.id)
                # The app paused it, so "pause" is what the user overrode, even
                # if presence is momentarily unknown.
                st.user_hold[c.id] = "pause" if d.state == "hold" else d.state
                row["owned"] = False
                self._event("warning", f"user resumed {c.name}; leaving it alone until rules change",
                            conn=c.id)
            if c.id in st.user_hold:
                if d.state == st.user_hold[c.id] or d.state == "hold":
                    row["reason"] = "user resumed it; waiting for rules to change"
                    continue
                del st.user_hold[c.id]
            if d.state == "hold":
                continue
            if d.state == "pause" and not c.paused:
                if not self._hold_ok(c.id, config):
                    row["reason"] += " (waiting for minimum hold time)"
                    continue
                if config.mechanism == "package":
                    self._event("warning", PACKAGE_WARNING)
                try:
                    self.mechanism.pause(c.id)
                except MechanismError as e:
                    self._event("error", f"pause {c.name} failed: {e}", conn=c.id)
                    continue
                st.owned.add(c.id)
                st.last_change[c.id] = self._clock()
                row.update(paused=True, owned=True)
                self._event("info", f"paused {c.name}: {d.reason}", conn=c.id)
            elif d.state == "run" and c.paused:
                if c.id not in st.owned:
                    row["reason"] = "paused by user"
                    continue
                if not self._hold_ok(c.id, config):
                    row["reason"] += " (waiting for minimum hold time)"
                    continue
                try:
                    self.mechanism.resume(c.id)
                except MechanismError as e:
                    self._event("error", f"resume {c.name} failed: {e}", conn=c.id)
                    continue
                st.owned.discard(c.id)
                st.last_change[c.id] = self._clock()
                row.update(paused=False, owned=False)
                self._event("info", f"resumed {c.name}: {d.reason}", conn=c.id)
        return out

    def release_all(self) -> None:
        for conn_id in sorted(self.state.owned):
            try:
                self.mechanism.resume(conn_id)
                self.state.owned.discard(conn_id)
                self._event("info", f"resumed connection {conn_id} on stop", conn=conn_id)
            except MechanismError as e:
                self._event("error", f"resume {conn_id} on stop failed: {e}", conn=conn_id)
