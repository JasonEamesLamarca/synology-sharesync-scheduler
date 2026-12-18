from datetime import datetime

from sss.config import Config, Override, Rule, Target, Window
from sss.decide import Decision, decide

MON_NOON = datetime(2026, 12, 14, 12, 0)
MON_NIGHT = datetime(2026, 12, 14, 22, 0)

LAPTOP = Target(id="laptop", host="192.168.1.50")
PAUSE_WHILE_LAPTOP = Rule(id="laptop-home", kind="presence", effect="pause",
                          connections="all", target="laptop", when="online")
WORK_HOURS = Rule(id="work-hours", kind="schedule", effect="allow_only", connections="all",
                  windows=[Window(days=["mon"], start="08:00", end="18:00")])


def cfg(*rules, override=None):
    return Config(targets=[LAPTOP], rules=list(rules), override=override)


def test_no_rules_runs():
    assert decide(5, cfg(), {}, MON_NOON).state == "run"


def test_pause_while_online():
    d = decide(5, cfg(PAUSE_WHILE_LAPTOP), {"laptop": True}, MON_NOON)
    assert d.state == "pause" and "laptop-home" in d.reason
    assert decide(5, cfg(PAUSE_WHILE_LAPTOP), {"laptop": False}, MON_NOON).state == "run"


def test_pause_while_offline():
    r = Rule(id="r", kind="presence", effect="pause", connections="all", target="laptop", when="offline")
    assert decide(5, cfg(r), {"laptop": False}, MON_NOON).state == "pause"
    assert decide(5, cfg(r), {"laptop": True}, MON_NOON).state == "run"


def test_allow_only_presence():
    r = Rule(id="r", kind="presence", effect="allow_only", connections="all", target="laptop", when="online")
    assert decide(5, cfg(r), {"laptop": True}, MON_NOON).state == "run"
    assert decide(5, cfg(r), {"laptop": False}, MON_NOON).state == "pause"


def test_allow_only_schedule_outside():
    assert decide(5, cfg(WORK_HOURS), {}, MON_NIGHT).state == "pause"
    assert decide(5, cfg(WORK_HOURS), {}, MON_NOON).state == "run"


def test_combination():
    d = decide(5, cfg(WORK_HOURS, PAUSE_WHILE_LAPTOP), {"laptop": True}, MON_NOON)
    assert d.state == "pause" and "laptop-home" in d.reason


def test_unknown_presence_holds():
    d = decide(5, cfg(PAUSE_WHILE_LAPTOP), {"laptop": None}, MON_NOON)
    assert d.state == "hold" and "laptop" in d.reason


def test_missing_presence_key_holds():
    assert decide(5, cfg(PAUSE_WHILE_LAPTOP), {}, MON_NOON).state == "hold"


def test_unknown_ignored_when_already_paused():
    d = decide(5, cfg(WORK_HOURS, PAUSE_WHILE_LAPTOP), {"laptop": None}, MON_NIGHT)
    assert d.state == "pause" and "work-hours" in d.reason


def test_override_wins_until_expiry():
    c = cfg(override=Override(state="pause", until="2026-12-14T10:00:00"))
    assert decide(5, c, {}, datetime(2026, 12, 14, 9, 59)) == Decision("pause", "manual override")
    assert decide(5, c, {}, datetime(2026, 12, 14, 10, 0)).state == "run"


def test_override_without_until():
    c = cfg(PAUSE_WHILE_LAPTOP, override=Override(state="run", until=None))
    assert decide(5, c, {"laptop": True}, MON_NOON) == Decision("run", "manual override")


def test_rule_scoped_to_other_connection_ignored():
    r = Rule(id="r", kind="presence", effect="pause", connections=[7], target="laptop", when="online")
    assert decide(5, cfg(r), {"laptop": True}, MON_NOON).state == "run"
    assert decide(7, cfg(r), {"laptop": True}, MON_NOON).state == "pause"
