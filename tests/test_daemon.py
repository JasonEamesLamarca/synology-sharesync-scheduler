import json
import os
from datetime import datetime

from sss.config import config_to_dict, default_config
from sss.daemon import Daemon, EventLog
from sss.mechanisms import ConnState, FakeMechanism
from sss.presence import ProbeResult

NOW = datetime(2026, 12, 14, 12, 0)


def write(var, name, data):
    with open(os.path.join(var, name), "w") as f:
        json.dump(data, f)


def read(var, name):
    with open(os.path.join(var, name)) as f:
        return json.load(f)


def enabled_config(**kw):
    d = config_to_dict(default_config())
    d.update(enabled=True, min_hold_seconds=0,
             targets=[{"id": "laptop", "host": "192.168.1.50", "fail_threshold": 1}],
             rules=[{"id": "r", "kind": "presence", "target": "laptop", "when": "online",
                     "effect": "pause", "connections": "all"}])
    d.update(kw)
    return d


class Env:
    def __init__(self, var, online=True, paused=False):
        self.var = str(var)
        self.mech = FakeMechanism([ConnState(5, "remote", paused)])
        self.notes = []
        self.online = online
        self.t = 1000.0
        self.d = Daemon(self.var, mechanism_factory=lambda name: self.mech,
                        notifier=self.notes.append,
                        probe=lambda h, to: ProbeResult(ok=self.online, error=None),
                        clock=lambda: self.t, mono=lambda: self.t, now_fn=lambda: NOW)


def test_once_writes_state_and_event(tmp_path):
    write(tmp_path, "config.json", enabled_config())
    e = Env(tmp_path)
    e.d.startup()
    e.d.step()
    st = read(tmp_path, "state.json")
    assert st["status"][0]["paused"] is True and st["presence"] == {"laptop": True}
    assert st["clean_exit"] is False and st["stopped"] is False
    assert read(tmp_path, "engine.json")["owned"] == [5]
    lines = open(os.path.join(tmp_path, "events.log")).read().splitlines()
    assert any("paused remote" in json.loads(l)["msg"] for l in lines)
    assert all("ts" in json.loads(l) for l in lines)


def test_missing_config_is_monitor_only(tmp_path):
    e = Env(tmp_path)
    e.d.startup()
    e.d.step()
    assert e.mech.calls == []
    assert read(tmp_path, "state.json")["enabled"] is False


def test_invalid_config_keeps_last_good(tmp_path):
    write(tmp_path, "config.json", enabled_config())
    e = Env(tmp_path)
    e.d.startup()
    e.d.step()
    bad = enabled_config()
    bad["targets"][0]["host"] = "-f"
    write(tmp_path, "config.json", bad)
    os.utime(os.path.join(tmp_path, "config.json"), (2000, 2000))
    e.d.step()
    assert e.d.config.targets[0].host == "192.168.1.50"
    st = read(tmp_path, "state.json")
    assert "targets[0].host" in st["config_error"]


def test_stop_requested_releases_and_idles(tmp_path):
    write(tmp_path, "config.json", enabled_config())
    e = Env(tmp_path)
    e.d.startup()
    e.d.step()                                    # pauses
    write(tmp_path, "control.json", {"stop_requested": True})
    e.d.step()
    assert e.mech.calls[-1] == ("resume", 5)
    assert read(tmp_path, "state.json")["stopped"] is True
    e.d.step()                                    # stays idle, no new calls
    assert e.mech.calls == [("pause", 5), ("resume", 5)]
    write(tmp_path, "control.json", {"stop_requested": False})
    e.d.step()                                    # started again
    assert e.mech.calls[-1] == ("pause", 5)


def test_stop_without_resume_on_stop(tmp_path):
    write(tmp_path, "config.json", enabled_config(resume_on_stop=False))
    e = Env(tmp_path)
    e.d.startup()
    e.d.step()
    write(tmp_path, "control.json", {"stop_requested": True})
    e.d.step()
    assert e.mech.calls == [("pause", 5)]


def test_exit_requested_sets_should_exit(tmp_path):
    write(tmp_path, "config.json", enabled_config())
    e = Env(tmp_path)
    e.d.startup()
    e.d.step()
    write(tmp_path, "control.json", {"stop_requested": True, "exit": True})
    e.d.step()
    assert e.d.should_exit is True and e.mech.calls[-1] == ("resume", 5)


def test_unclean_previous_run_notifies(tmp_path):
    write(tmp_path, "state.json", {"clean_exit": False})
    e = Env(tmp_path)
    e.d.startup()
    assert any("unexpected" in n for n in e.notes)


def test_clean_previous_run_no_notify(tmp_path):
    write(tmp_path, "state.json", {"clean_exit": True})
    e = Env(tmp_path)
    e.d.startup()
    e.d.shutdown()
    assert e.notes == []
    assert read(tmp_path, "state.json")["clean_exit"] is True


def test_error_notifies_rate_limited(tmp_path):
    write(tmp_path, "config.json", enabled_config())
    e = Env(tmp_path)
    e.mech.fail_on = "pause"
    e.d.startup()
    e.d.step()
    e.d.step()
    assert len(e.notes) == 1
    e.t += 3601
    e.d.step()
    assert len(e.notes) == 2


def test_log_rotation_at_1mib(tmp_path):
    log = EventLog(str(tmp_path / "events.log"), max_bytes=1024 * 1024, keep=3)
    for i in range(15000):  # ~5 MB: enough for 3+ rotations
        log.write({"level": "info", "msg": "x" * 300, "ts": "t"})
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["events.log", "events.log.1", "events.log.2", "events.log.3"]
    assert os.path.getsize(tmp_path / "events.log") <= 1024 * 1024
    assert len(log.tail(100)) == 100


def test_files_world_readable(tmp_path):
    e = Env(tmp_path)
    e.d.startup()
    e.d.step()
    for n in ("state.json", "events.log"):
        assert os.stat(os.path.join(tmp_path, n)).st_mode & 0o044 == 0o044


def test_upgrade_request_notifies_owner(tmp_path):
    # postupgrade drops restart.request. The service runs from a root-owned copy,
    # so it cannot load new code itself: it tells the admin to re-run the boot task.
    e = Env(tmp_path)
    e.d.startup()
    open(os.path.join(tmp_path, "restart.request"), "w").close()
    write(tmp_path, "control.json", {"stop_requested": False})
    e.d.step()
    assert not os.path.exists(os.path.join(tmp_path, "restart.request"))
    assert any("Task Scheduler" in n for n in e.notes)
    assert read(tmp_path, "state.json")["upgrade_pending"] is True


def test_state_reports_version(tmp_path):
    from sss import __version__
    e = Env(tmp_path)
    e.d.startup()
    assert read(tmp_path, "state.json")["version"] == __version__

def test_control_change_wakes_daemon(tmp_path):
    e = Env(tmp_path)
    e.d.startup()
    assert e.d.control_changed() is False
    write(tmp_path, "control.json", {"stop_requested": True})
    os.utime(os.path.join(tmp_path, "control.json"), (5000, 5000))
    assert e.d.control_changed() is True
    assert e.d.control_changed() is False


def test_fresh_start_clears_upgrade_request(tmp_path):
    # The boot task copies the newest code before starting us, so a marker left
    # by postupgrade is already satisfied.
    open(os.path.join(tmp_path, "restart.request"), "w").close()
    e = Env(tmp_path)
    e.d.startup()
    e.d.step()
    assert e.notes == []
    assert read(tmp_path, "state.json")["upgrade_pending"] is False


def _linked_env(tmp_path):
    real = tmp_path / "appdata"
    real.mkdir()
    link = tmp_path / "var"
    os.symlink(str(real), str(link))
    write(str(real), "config.json", enabled_config())
    return Env(link), real, link


def test_var_link_rebuilt_during_upgrade_does_not_stop_daemon(tmp_path):
    # DSM recreates /var/packages/<pkg>/ (and its var -> @appdata link) during an
    # upgrade; the daemon must not read the brief gap as "uninstalled".
    import threading
    e, real, link = _linked_env(tmp_path)
    os.unlink(str(link))
    stop = threading.Event()
    stop.set()
    e.d.run(stop)
    msgs = [json.loads(l)["msg"] for l in open(os.path.join(str(real), "events.log"))]
    assert msgs[-1] == "daemon exiting"
    assert read(str(real), "state.json")["clean_exit"] is True


def test_daemon_uses_real_var_path(tmp_path):
    e, real, link = _linked_env(tmp_path)
    assert e.d.var == os.path.realpath(str(link))
