from datetime import datetime

from sss.config import Config, Override, Rule, Target
from sss.engine import Engine, EngineState, load_state, save_state
from sss.mechanisms import ConnState, FakeMechanism, MechanismError

NOW = datetime(2026, 12, 14, 12, 0)
LAPTOP = Target(id="laptop", host="h")
PAUSE_RULE = Rule(id="laptop-home", kind="presence", effect="pause", connections="all",
                  target="laptop", when="online")


def cfg(enabled=True, **kw):
    return Config(enabled=enabled, targets=[LAPTOP], rules=[PAUSE_RULE], **kw)


class Clock:
    def __init__(self):
        self.t = 10000.0

    def __call__(self):
        return self.t


def make(paused=False):
    mech = FakeMechanism([ConnState(5, "remote", paused)])
    events = []
    clock = Clock()
    eng = Engine(mech, EngineState(), clock=clock, log=events.append)
    return eng, mech, events, clock


def test_pauses_and_owns():
    eng, mech, events, _ = make()
    status = eng.tick(cfg(), {"laptop": True}, NOW)
    assert mech.calls == [("pause", 5)]
    assert eng.state.owned == {5}
    assert status[0]["paused"] is True and status[0]["owned"] is True
    assert any("paused" in e["msg"] for e in events)


def test_resumes_owned():
    eng, mech, _, clock = make()
    eng.tick(cfg(min_hold_seconds=0), {"laptop": True}, NOW)
    eng.tick(cfg(min_hold_seconds=0), {"laptop": False}, NOW)
    assert mech.calls == [("pause", 5), ("resume", 5)]
    assert eng.state.owned == set()


def test_never_resumes_user_pause():
    eng, mech, _, _ = make(paused=True)
    status = eng.tick(cfg(), {"laptop": False}, NOW)
    assert mech.calls == []
    assert status[0]["reason"] == "paused by user"


def test_user_resume_is_respected():
    eng, mech, events, clock = make()
    c = cfg(min_hold_seconds=0)
    eng.tick(c, {"laptop": True}, NOW)            # app pauses
    mech.conns[5] = ConnState(5, "remote", False)  # user resumes in ShareSync UI
    eng.tick(c, {"laptop": True}, NOW)
    assert mech.calls == [("pause", 5)]            # not re-paused
    assert 5 not in eng.state.owned and eng.state.user_hold == {5: "pause"}
    assert any("user resumed" in e["msg"] for e in events)
    eng.tick(c, {"laptop": False}, NOW)            # decision changes to run -> hold released
    assert eng.state.user_hold == {}
    eng.tick(c, {"laptop": True}, NOW)             # and back to pause -> app pauses again
    assert mech.calls == [("pause", 5), ("pause", 5)]


def test_min_hold_blocks_flapping():
    eng, mech, _, clock = make()
    c = cfg(min_hold_seconds=120)
    eng.tick(c, {"laptop": True}, NOW)
    clock.t += 60
    status = eng.tick(c, {"laptop": False}, NOW)
    assert mech.calls == [("pause", 5)]
    assert "hold time" in status[0]["reason"]
    clock.t += 60
    eng.tick(c, {"laptop": False}, NOW)
    assert mech.calls == [("pause", 5), ("resume", 5)]


def test_hold_decision_does_nothing():
    eng, mech, _, _ = make()
    status = eng.tick(cfg(), {"laptop": None}, NOW)
    assert mech.calls == [] and status[0]["desired"] == "hold"


def test_monitor_mode_makes_no_calls():
    eng, mech, _, _ = make()
    status = eng.tick(cfg(enabled=False), {"laptop": True}, NOW)
    assert mech.calls == []
    assert status[0]["reason"].startswith("monitor only:")
    assert status[0]["desired"] == "pause"


def test_mechanism_error_logged_state_unchanged():
    eng, mech, events, _ = make()
    mech.fail_on = "pause"
    eng.tick(cfg(), {"laptop": True}, NOW)
    assert eng.state.owned == set()
    assert any(e["level"] == "error" for e in events)


def test_list_error_logged():
    eng, mech, events, _ = make()
    mech.fail_on = "list"
    assert eng.tick(cfg(), {"laptop": True}, NOW) == []
    assert events[-1]["level"] == "error"


def test_release_all_resumes_only_owned():
    mech = FakeMechanism([ConnState(5, "a", False), ConnState(6, "b", True)])
    eng = Engine(mech, EngineState(), clock=Clock(), log=lambda e: None)
    eng.tick(cfg(), {"laptop": True}, NOW)  # pauses 5 (owned); 6 is the user's
    eng.release_all()
    assert ("resume", 6) not in mech.calls and mech.calls[-1] == ("resume", 5)
    assert eng.state.owned == set()


def test_package_mechanism_warning_logged():
    eng, mech, events, _ = make()
    eng.tick(cfg(mechanism="package"), {"laptop": True}, NOW)
    assert any("all Drive clients" in e["msg"] for e in events)


def test_override_applies():
    eng, mech, _, _ = make()
    eng.tick(cfg(override=Override(state="pause")), {"laptop": False}, NOW)
    assert mech.calls == [("pause", 5)]


def test_state_roundtrip_atomic(tmp_path):
    p = str(tmp_path / "state.json")
    st = EngineState(owned={5}, user_hold={6: "pause"}, last_change={5: 12.5})
    save_state(p, st)
    assert load_state(p) == st
    assert not [f for f in tmp_path.iterdir() if f.name != "state.json"]
    assert (tmp_path / "state.json").stat().st_mode & 0o777 == 0o644


def test_load_state_missing(tmp_path):
    assert load_state(str(tmp_path / "nope.json")) == EngineState()


def test_user_resume_during_hold_not_repaused():
    eng, mech, _, _ = make()
    c = cfg(min_hold_seconds=0)
    eng.tick(c, {"laptop": True}, NOW)             # app pauses
    mech.conns[5] = ConnState(5, "remote", False)  # user resumes while presence unknown
    eng.tick(c, {"laptop": None}, NOW)
    eng.tick(c, {"laptop": True}, NOW)             # presence known again, still "pause"
    assert mech.calls == [("pause", 5)]


RUN_1H = Override(state="run", until="2026-12-14T13:00:00")
PAUSE_1H = Override(state="pause", until="2026-12-14T13:00:00")


def test_override_run_takes_over_user_pause():
    eng, mech, events, _ = make(paused=True)
    status = eng.tick(cfg(override=RUN_1H), {"laptop": True}, NOW)
    assert mech.calls == [("resume", 5)]
    assert status[0]["paused"] is False
    assert any("took over" in e["msg"] for e in events)


def test_override_pause_takes_ownership_of_user_pause():
    eng, mech, _, clock = make(paused=True)
    eng.tick(cfg(override=PAUSE_1H), {"laptop": False}, NOW)
    assert mech.calls == [] and eng.state.owned == {5}
    clock.t += 1000  # override over; rules say run -> the app now resumes it
    eng.tick(cfg(override=None), {"laptop": False}, datetime(2026, 12, 14, 13, 30))
    assert mech.calls == [("resume", 5)]


def test_takeover_happens_once_per_override():
    eng, mech, _, clock = make(paused=True)
    c = cfg(override=RUN_1H, min_hold_seconds=0)
    eng.tick(c, {}, NOW)                                     # takes over, resumes
    mech.conns[5] = ConnState(5, "remote", True)             # user pauses by hand again
    status = eng.tick(c, {}, NOW)
    assert mech.calls == [("resume", 5)]                     # not resumed a second time
    assert status[0]["reason"] == "paused by user"


def test_takeover_survives_restart(tmp_path):
    eng, mech, _, _ = make(paused=True)
    c = cfg(override=RUN_1H, min_hold_seconds=0)
    eng.tick(c, {}, NOW)
    p = str(tmp_path / "engine.json")
    save_state(p, eng.state)
    mech.conns[5] = ConnState(5, "remote", True)
    eng2 = Engine(mech, load_state(p), clock=Clock())
    eng2.tick(c, {}, NOW)
    assert mech.calls == [("resume", 5)]


def test_takeover_clears_user_hold():
    eng, mech, _, _ = make()
    eng.state.user_hold[5] = "run"
    eng.tick(cfg(override=PAUSE_1H, min_hold_seconds=0), {}, NOW)
    assert mech.calls == [("pause", 5)] and 5 not in eng.state.user_hold


def test_expired_override_takes_nothing_over():
    eng, mech, _, _ = make(paused=True)
    late = datetime(2026, 12, 14, 14, 0)
    status = eng.tick(cfg(override=RUN_1H), {"laptop": False}, late)
    assert mech.calls == [] and status[0]["reason"] == "paused by user"


def test_monitor_mode_takes_nothing_over():
    eng, mech, _, _ = make(paused=True)
    eng.tick(cfg(enabled=False, override=RUN_1H), {}, NOW)
    assert mech.calls == [] and eng.state.owned == set()
