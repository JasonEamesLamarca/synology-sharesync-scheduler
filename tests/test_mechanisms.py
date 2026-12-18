import json
import subprocess

import pytest

from sss.mechanisms import (
    ConnectionMechanism, ConnState, FakeMechanism, MechanismError, PackageMechanism,
)

SYNO = "/usr/syno/bin/synowebapi"
API = "api=SYNO.SynologyDriveShareSync.Connection"


def listing(status):
    return json.dumps({"data": {"conn": [{"id": 5, "server_name": "remote", "status": status}],
                                "is_pause": status == "pause", "total": 1},
                       "httpd_restart": False, "success": True})


OK = json.dumps({"httpd_restart": False, "success": True})


class Runner:
    """Fake synowebapi: tracks a paused flag that pause/resume change."""

    def __init__(self, paused=False, effective=True, fail=None):
        self.paused, self.effective, self.fail, self.calls = paused, effective, fail, []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        method = [a for a in argv if a.startswith("method=")][0][7:]
        if self.fail:
            return subprocess.CompletedProcess(argv, 0, stdout=self.fail, stderr="[Line 285] x")
        if method in ("pause", "resume"):
            if self.effective:
                self.paused = method == "pause"
            return subprocess.CompletedProcess(argv, 0, stdout=OK, stderr="[Line 285] x")
        return subprocess.CompletedProcess(argv, 0, stdout=listing("pause" if self.paused else "syncing"),
                                           stderr="[Line 285] x")


def test_list_parses_status():
    m = ConnectionMechanism(runner=Runner(paused=True), sleep=lambda s: None)
    assert m.list() == [ConnState(id=5, name="remote", paused=True)]


def test_pause_argv():
    r = Runner()
    ConnectionMechanism(runner=r, sleep=lambda s: None).pause(5)
    assert r.calls[0] == [SYNO, "--exec", API, "method=pause", "version=1", "id=5"]


def test_argv_prefix_for_dev():
    r = Runner()
    ConnectionMechanism(runner=r, argv_prefix=["sudo", "-n"], sleep=lambda s: None).list()
    assert r.calls[0][:3] == ["sudo", "-n", SYNO]


def test_error_raises():
    r = Runner(fail=json.dumps({"success": False, "error": {"code": 401}}))
    with pytest.raises(MechanismError, match="401"):
        ConnectionMechanism(runner=r, sleep=lambda s: None).list()


def test_garbage_output_raises():
    r = Runner(fail="not json")
    with pytest.raises(MechanismError):
        ConnectionMechanism(runner=r, sleep=lambda s: None).list()


def test_ineffective_pause_raises():
    # synowebapi reports success even for a nonexistent id (spike A), so verify.
    r = Runner(effective=False)
    with pytest.raises(MechanismError, match="did not take effect"):
        ConnectionMechanism(runner=r, sleep=lambda s: None).pause(5)


def test_package_mechanism_argv():
    calls = []

    def runner(argv, **kw):
        calls.append(argv)
        out = json.dumps({"package": "SynologyDrive", "status": "running"}) if argv[1] == "status" else "{}"
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")

    m = PackageMechanism(runner=runner)
    assert m.list() == [ConnState(id=0, name="Synology Drive Server (whole package)", paused=False)]
    m.pause(0)
    m.resume(0)
    assert calls[1] == ["/usr/syno/bin/synopkg", "stop", "SynologyDrive"]
    assert calls[2] == ["/usr/syno/bin/synopkg", "start", "SynologyDrive"]


def test_fake_mechanism_records():
    f = FakeMechanism([ConnState(5, "x", False)])
    f.pause(5)
    assert f.calls == [("pause", 5)] and f.list()[0].paused is True
