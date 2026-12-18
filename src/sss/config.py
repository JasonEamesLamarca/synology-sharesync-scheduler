"""Configuration model and validation.

The config is written by the web UI (running as the unprivileged package user)
and read by the root daemon, so validation here is a security boundary: every
value that reaches a subprocess must pass it.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Union

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
MECHANISMS = ["connection", "package"]
_TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")
_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class ConfigError(ValueError):
    """Invalid configuration; the message starts with the offending field path."""


@dataclass(frozen=True)
class Target:
    id: str
    host: str
    interval_seconds: int = 30
    timeout_seconds: int = 2
    fail_threshold: int = 3
    ok_threshold: int = 1


@dataclass(frozen=True)
class Window:
    days: List[str]
    start: str
    end: str


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str
    effect: str
    connections: Union[str, List[int]]
    target: Optional[str] = None
    when: Optional[str] = None
    windows: List[Window] = field(default_factory=list)


@dataclass(frozen=True)
class Override:
    state: str
    until: Optional[str] = None


@dataclass(frozen=True)
class Config:
    enabled: bool = False
    tick_seconds: int = 30
    min_hold_seconds: int = 120
    mechanism: str = "connection"
    resume_on_stop: bool = True
    targets: List[Target] = field(default_factory=list)
    rules: List[Rule] = field(default_factory=list)
    override: Optional[Override] = None


def default_config() -> Config:
    return Config()


def is_valid_host(host: Any) -> bool:
    if not isinstance(host, str) or not host or len(host) > 253:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    return all(_LABEL_RE.match(label) for label in host.split("."))


def parse_time(value: Any, path: str, allow_2400: bool = False) -> int:
    """Return minutes since midnight for a 24-hour 'HH:MM' string. With
    allow_2400 (window ends only), '24:00' means the end of the day (1440)."""
    if allow_2400 and value == "24:00":
        return 24 * 60
    m = _TIME_RE.match(value) if isinstance(value, str) else None
    if not m:
        rng = "00:00-24:00" if allow_2400 else "00:00-23:59"
        raise ConfigError(f"{path}: must be 24-hour HH:MM ({rng}), got {value!r}")
    return int(m.group(1)) * 60 + int(m.group(2))


def _check_keys(d: Any, path: str, required: List[str], optional: List[str]) -> Dict[str, Any]:
    if not isinstance(d, dict):
        raise ConfigError(f"{path}: must be an object")
    unknown = sorted(set(d) - set(required) - set(optional))
    if unknown:
        raise ConfigError(f"{path}: unknown key(s) {', '.join(unknown)}")
    for k in required:
        if k not in d:
            raise ConfigError(f"{path}.{k}: required")
    return d


def _int(d: Dict[str, Any], key: str, path: str, default: int, lo: int, hi: int) -> int:
    v = d.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ConfigError(f"{path}.{key}: must be an integer {lo}-{hi}, got {v!r}")
    return v


def _bool(d: Dict[str, Any], key: str, path: str, default: bool) -> bool:
    v = d.get(key, default)
    if not isinstance(v, bool):
        raise ConfigError(f"{path}.{key}: must be true or false")
    return v


def _choice(v: Any, path: str, choices: List[str]) -> str:
    if v not in choices:
        raise ConfigError(f"{path}: must be one of {', '.join(choices)}, got {v!r}")
    return v


def _ident(v: Any, path: str) -> str:
    if not isinstance(v, str) or not _ID_RE.match(v):
        raise ConfigError(f"{path}: must be 1-64 characters of letters, digits, _ . -")
    return v


def _parse_target(d: Any, path: str) -> Target:
    _check_keys(d, path, ["id", "host"],
                ["interval_seconds", "timeout_seconds", "fail_threshold", "ok_threshold"])
    if not is_valid_host(d["host"]):
        raise ConfigError(f"{path}.host: not a valid IP address or hostname: {d['host']!r}")
    return Target(
        id=_ident(d["id"], f"{path}.id"),
        host=d["host"],
        interval_seconds=_int(d, "interval_seconds", path, 30, 5, 3600),
        timeout_seconds=_int(d, "timeout_seconds", path, 2, 1, 30),
        fail_threshold=_int(d, "fail_threshold", path, 3, 1, 100),
        ok_threshold=_int(d, "ok_threshold", path, 1, 1, 100),
    )


def _parse_window(d: Any, path: str) -> Window:
    _check_keys(d, path, ["days", "start", "end"], [])
    days = d["days"]
    if not isinstance(days, list) or not days or any(x not in DAYS for x in days):
        raise ConfigError(f"{path}.days: must be a non-empty list of {', '.join(DAYS)}")
    start = parse_time(d["start"], f"{path}.start")
    end = parse_time(d["end"], f"{path}.end", allow_2400=True)
    if start == end:
        raise ConfigError(f"{path}: start and end must differ")
    return Window(days=list(days), start=d["start"], end=d["end"])


def _parse_rule(d: Any, path: str, target_ids: List[str]) -> Rule:
    _check_keys(d, path, ["id", "kind", "effect", "connections"], ["target", "when", "windows"])
    kind = _choice(d["kind"], f"{path}.kind", ["presence", "schedule"])
    effect = _choice(d["effect"], f"{path}.effect", ["pause", "allow_only"])
    conns = d["connections"]
    if conns != "all":
        if (not isinstance(conns, list) or not conns
                or any(isinstance(c, bool) or not isinstance(c, int) or c < 0 for c in conns)):
            raise ConfigError(f"{path}.connections: must be \"all\" or a non-empty list of connection ids")
        conns = list(conns)
    target = when = None
    windows: List[Window] = []
    if kind == "presence":
        for k in ("target", "when"):
            if k not in d:
                raise ConfigError(f"{path}.{k}: required for presence rules")
        if d["target"] not in target_ids:
            raise ConfigError(f"{path}.target: unknown target {d['target']!r}")
        target = d["target"]
        when = _choice(d["when"], f"{path}.when", ["online", "offline"])
        if "windows" in d:
            raise ConfigError(f"{path}.windows: not allowed for presence rules")
    else:
        if "target" in d or "when" in d:
            raise ConfigError(f"{path}: target/when not allowed for schedule rules")
        ws = d.get("windows")
        if not isinstance(ws, list) or not ws:
            raise ConfigError(f"{path}.windows: required, a non-empty list")
        windows = [_parse_window(w, f"{path}.windows[{i}]") for i, w in enumerate(ws)]
    return Rule(id=_ident(d["id"], f"{path}.id"), kind=kind, effect=effect, connections=conns,
                target=target, when=when, windows=windows)


def _parse_override(d: Any) -> Optional[Override]:
    if d is None:
        return None
    _check_keys(d, "override", ["state"], ["until"])
    state = _choice(d["state"], "override.state", ["run", "pause"])
    until = d.get("until")
    if until is not None:
        from datetime import datetime
        try:
            parsed = datetime.fromisoformat(until)
        except (TypeError, ValueError):
            raise ConfigError(f"override.until: must be an ISO date-time, got {until!r}")
        if parsed.tzinfo is not None:
            raise ConfigError("override.until: must be local time without a timezone")
    return Override(state=state, until=until)


def _unique(ids: List[str], path: str) -> None:
    seen = set()
    for i in ids:
        if i in seen:
            raise ConfigError(f"{path}: duplicate id {i!r}")
        seen.add(i)


def parse_config(data: Any) -> Config:
    d = _check_keys(data, "config", [], [
        "version", "enabled", "tick_seconds", "min_hold_seconds", "mechanism",
        "resume_on_stop", "targets", "rules", "override"])
    if d.get("version", 1) != 1:
        raise ConfigError("config.version: unsupported version")
    targets_raw = d.get("targets", [])
    rules_raw = d.get("rules", [])
    if not isinstance(targets_raw, list):
        raise ConfigError("targets: must be a list")
    if not isinstance(rules_raw, list):
        raise ConfigError("rules: must be a list")
    targets = [_parse_target(t, f"targets[{i}]") for i, t in enumerate(targets_raw)]
    _unique([t.id for t in targets], "targets")
    tids = [t.id for t in targets]
    rules = [_parse_rule(r, f"rules[{i}]", tids) for i, r in enumerate(rules_raw)]
    _unique([r.id for r in rules], "rules")
    return Config(
        enabled=_bool(d, "enabled", "config", False),
        tick_seconds=_int(d, "tick_seconds", "config", 30, 5, 3600),
        min_hold_seconds=_int(d, "min_hold_seconds", "config", 120, 0, 86400),
        mechanism=_choice(d.get("mechanism", "connection"), "mechanism", MECHANISMS),
        resume_on_stop=_bool(d, "resume_on_stop", "config", True),
        targets=targets,
        rules=rules,
        override=_parse_override(d.get("override")),
    )


def config_to_dict(c: Config) -> Dict[str, Any]:
    d = asdict(c)
    d["version"] = 1
    for r in d["rules"]:
        if r["kind"] == "presence":
            del r["windows"]
        else:
            del r["target"], r["when"]
    return d


def load_config(path: str) -> Config:
    if not os.path.lexists(path):
        return default_config()
    from .fsutil import UnsafeFile, read_regular
    try:
        raw = read_regular(path)
    except UnsafeFile as e:
        raise ConfigError(f"config: {path} is not a regular file") from e
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ConfigError(f"config: not valid JSON ({e})")
    return parse_config(data)
