"""Presence detection by ICMP ping, with debounce."""
from __future__ import annotations

import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from .config import Target

PING = "/bin/ping"


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    error: Optional[str]


def ping(host: str, timeout_seconds: int, runner=subprocess.run) -> ProbeResult:
    argv = [PING, "-c", "1", "-W", str(timeout_seconds), host]
    try:
        p = runner(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                   universal_newlines=True, timeout=timeout_seconds + 5)
    except (OSError, subprocess.SubprocessError) as e:
        return ProbeResult(ok=False, error=str(e)[:200])
    if p.returncode == 0:
        return ProbeResult(ok=True, error=None)
    if p.returncode == 1:
        return ProbeResult(ok=False, error=None)
    first = (p.stderr or "").strip().splitlines()
    return ProbeResult(ok=False, error=(first[0] if first else f"ping exit {p.returncode}")[:200])


class Debouncer:
    def __init__(self, fail_threshold: int, ok_threshold: int):
        self.fail_threshold = fail_threshold
        self.ok_threshold = ok_threshold
        self._state: Optional[bool] = None
        self._oks = 0
        self._fails = 0

    @property
    def state(self) -> Optional[bool]:
        return self._state

    def update(self, ok: bool) -> Optional[bool]:
        if ok:
            self._oks += 1
            self._fails = 0
            if self._oks >= self.ok_threshold:
                self._state = True
        else:
            self._fails += 1
            self._oks = 0
            if self._fails >= self.fail_threshold:
                self._state = False
        return self._state


class PresenceMonitor:
    def __init__(self, targets: List[Target],
                 probe: Callable[[str, int], ProbeResult] = ping,
                 clock: Callable[[], float] = time.monotonic):
        self._probe = probe
        self._clock = clock
        self._targets: Dict[str, Target] = {}
        self._deb: Dict[str, Debouncer] = {}
        self._next: Dict[str, float] = {}
        self._reported: Dict[str, Optional[bool]] = {}
        self.last_errors: Dict[str, Optional[str]] = {}
        self.set_targets(targets)

    def set_targets(self, targets: List[Target]) -> None:
        """Replace the target list; keep state for targets whose settings are unchanged."""
        new = {t.id: t for t in targets}
        for tid in list(self._targets):
            if tid not in new or new[tid] != self._targets[tid]:
                for d in (self._targets, self._deb, self._next, self._reported, self.last_errors):
                    d.pop(tid, None)
        for tid, t in new.items():
            if tid not in self._targets:
                self._targets[tid] = t
                self._deb[tid] = Debouncer(t.fail_threshold, t.ok_threshold)
                self._next[tid] = 0.0
                self._reported[tid] = None
                self.last_errors[tid] = None

    def states(self) -> Dict[str, Optional[bool]]:
        return {tid: self._deb[tid].state for tid in self._targets}

    def poll(self) -> Dict[str, Optional[bool]]:
        now = self._clock()
        due = [t for tid, t in self._targets.items() if now >= self._next[tid]]
        if due:
            with ThreadPoolExecutor(max_workers=min(8, len(due))) as ex:
                results = list(ex.map(lambda t: self._probe(t.host, t.timeout_seconds), due))
            for t, r in zip(due, results):
                self._deb[t.id].update(r.ok)
                self.last_errors[t.id] = r.error
                self._next[t.id] = now + t.interval_seconds
        return self.states()

    def changes(self) -> List[Tuple[str, Optional[bool], Optional[bool]]]:
        out = []
        for tid, state in self.states().items():
            if state != self._reported[tid]:
                out.append((tid, self._reported[tid], state))
                self._reported[tid] = state
        return out
