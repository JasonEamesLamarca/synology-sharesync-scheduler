import subprocess

from sss.config import Target
from sss.presence import Debouncer, PresenceMonitor, ProbeResult, ping


def test_debounce_offline_needs_3_failures():
    d = Debouncer(fail_threshold=3, ok_threshold=1)
    assert d.update(False) is None
    assert d.update(False) is None
    assert d.update(False) is False
    assert d.update(True) is True
    assert d.update(False) is True
    assert d.update(False) is True
    assert d.update(False) is False


def test_debounce_online_threshold():
    d = Debouncer(fail_threshold=1, ok_threshold=2)
    assert d.update(True) is None
    assert d.update(True) is True
    assert d.update(False) is False
    assert d.update(True) is False
    assert d.update(True) is True


class FakeRunner:
    def __init__(self, rc, stderr=""):
        self.rc, self.stderr, self.calls = rc, stderr, []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, self.rc, stdout="", stderr=self.stderr)


def test_ping_rc_mapping():
    assert ping("h", 2, runner=FakeRunner(0)) == ProbeResult(ok=True, error=None)
    assert ping("h", 2, runner=FakeRunner(1)) == ProbeResult(ok=False, error=None)
    r = ping("h", 2, runner=FakeRunner(2, "ping: unknown host\nmore"))
    assert r == ProbeResult(ok=False, error="ping: unknown host")


def test_ping_error_truncated():
    r = ping("h", 2, runner=FakeRunner(2, "x" * 500))
    assert len(r.error) == 200


def test_ping_uses_list_args():
    fr = FakeRunner(0)
    ping("192.168.1.50", 2, runner=fr)
    argv, kw = fr.calls[0]
    assert argv == ["/bin/ping", "-c", "1", "-W", "2", "192.168.1.50"]
    assert not kw.get("shell")


def test_ping_runner_exception_is_error():
    def boom(argv, **kw):
        raise OSError("no such file")
    r = ping("h", 2, runner=boom)
    assert r.ok is False and "no such file" in r.error


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_monitor_respects_interval():
    calls = []

    def probe(host, timeout):
        calls.append(host)
        return ProbeResult(ok=True, error=None)

    clock = Clock()
    m = PresenceMonitor([Target(id="a", host="h", interval_seconds=30)], probe=probe, clock=clock)
    assert m.poll() == {"a": True}
    clock.t += 10
    m.poll()
    assert calls == ["h"]
    clock.t += 20
    m.poll()
    assert calls == ["h", "h"]


def test_unresolvable_counts_as_offline():
    def probe(host, timeout):
        return ProbeResult(ok=False, error="ping: unknown host")

    clock = Clock()
    m = PresenceMonitor([Target(id="a", host="nope", interval_seconds=5)], probe=probe, clock=clock)
    for _ in range(3):
        states = m.poll()
        clock.t += 5
    assert states == {"a": False}
    assert m.last_errors["a"] == "ping: unknown host"


def test_changes_reported_once():
    results = iter([True, True, False])

    def probe(host, timeout):
        return ProbeResult(ok=next(results), error=None)

    clock = Clock()
    m = PresenceMonitor([Target(id="a", host="h", interval_seconds=5, fail_threshold=1)],
                        probe=probe, clock=clock)
    m.poll(); assert m.changes() == [("a", None, True)]
    clock.t += 5; m.poll(); assert m.changes() == []
    clock.t += 5; m.poll(); assert m.changes() == [("a", True, False)]


def test_update_targets_keeps_state_for_unchanged():
    def probe(host, timeout):
        return ProbeResult(ok=True, error=None)

    clock = Clock()
    t = Target(id="a", host="h")
    m = PresenceMonitor([t], probe=probe, clock=clock)
    m.poll()
    m.set_targets([t, Target(id="b", host="h2")])
    assert m.states() == {"a": True, "b": None}
    m.set_targets([Target(id="a", host="other")])  # host changed -> reset
    assert m.states() == {"a": None}
