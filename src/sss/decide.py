"""Decide whether a ShareSync connection should run, pause, or be left alone."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

from .config import Config, Rule
from .schedule import in_windows


@dataclass(frozen=True)
class Decision:
    state: str  # "run" | "pause" | "hold"
    reason: str


def _applies(rule: Rule, conn_id: int) -> bool:
    return rule.connections == "all" or conn_id in rule.connections


def _describe(rule: Rule, cond: bool) -> str:
    if rule.kind == "presence":
        what = f"{rule.target} is {rule.when}" if cond else f"{rule.target} is not {rule.when}"
    else:
        what = "inside schedule window" if cond else "outside schedule window"
    verb = "pause while" if rule.effect == "pause" else "allow only while"
    return f"rule {rule.id} ({verb}): {what}"


def override_active(config: Config, now: datetime) -> bool:
    o = config.override
    return o is not None and (o.until is None or now < datetime.fromisoformat(o.until))


def decide(conn_id: int, config: Config, presence: Dict[str, Optional[bool]],
           now: datetime) -> Decision:
    if override_active(config, now):
        return Decision(config.override.state, "manual override")
    rules = [r for r in config.rules if _applies(r, conn_id)]
    if not rules:
        return Decision("run", "no rules")
    unknown: List[Rule] = []
    for r in rules:
        if r.kind == "schedule":
            cond: Optional[bool] = in_windows(r.windows, now)
        else:
            p = presence.get(r.target)
            cond = None if p is None else (p == (r.when == "online"))
        if cond is None:
            unknown.append(r)
            continue
        if (r.effect == "pause" and cond) or (r.effect == "allow_only" and not cond):
            return Decision("pause", _describe(r, cond))
    if unknown:
        return Decision("hold", f"waiting for {unknown[0].target} presence")
    return Decision("run", "all conditions allow")
