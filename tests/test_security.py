"""Root reads/writes files in a directory the unprivileged package user owns.
None of these operations may follow symlinks or block on special files."""
import json
import os

import pytest

from sss.config import ConfigError, load_config, parse_config
from sss.daemon import Daemon, EventLog, acquire_lock
from sss.engine import EngineState, atomic_write_json, load_state
from sss.fsutil import UnsafeFile, read_regular


def test_eventlog_does_not_follow_symlink(tmp_path):
    victim = tmp_path / "victim"
    victim.write_text("root secret\n")
    os.chmod(victim, 0o600)
    (tmp_path / "events.log").symlink_to(victim)
    EventLog(str(tmp_path / "events.log")).write({"msg": "x"})
    assert victim.read_text() == "root secret\n"
    assert victim.stat().st_mode & 0o777 == 0o600
    assert not (tmp_path / "events.log").is_symlink()


def test_lock_does_not_truncate_symlink_target(tmp_path):
    victim = tmp_path / "victim"
    victim.write_text("keep me")
    (tmp_path / "daemon.lock").symlink_to(victim)
    with pytest.raises(OSError):
        acquire_lock(str(tmp_path / "daemon.lock"))
    assert victim.read_text() == "keep me"


def test_lock_is_exclusive(tmp_path):
    a = acquire_lock(str(tmp_path / "l"))
    with pytest.raises(OSError):
        acquire_lock(str(tmp_path / "l"))
    os.close(a)


def test_read_regular_refuses_symlink_and_fifo(tmp_path):
    (tmp_path / "real.json").write_text("{}")
    (tmp_path / "link.json").symlink_to(tmp_path / "real.json")
    os.mkfifo(str(tmp_path / "fifo.json"))
    assert read_regular(str(tmp_path / "real.json")) == b"{}"
    with pytest.raises(UnsafeFile):
        read_regular(str(tmp_path / "link.json"))
    with pytest.raises(UnsafeFile):
        read_regular(str(tmp_path / "fifo.json"))  # must not block


def test_load_config_refuses_symlink(tmp_path):
    (tmp_path / "other.json").write_text(json.dumps({"enabled": True}))
    (tmp_path / "config.json").symlink_to(tmp_path / "other.json")
    with pytest.raises(ConfigError, match="not a regular file"):
        load_config(str(tmp_path / "config.json"))


def test_atomic_write_mode_and_replaces_symlink(tmp_path):
    victim = tmp_path / "victim"
    victim.write_text("keep")
    (tmp_path / "state.json").symlink_to(victim)
    atomic_write_json(str(tmp_path / "state.json"), {"a": 1})
    assert victim.read_text() == "keep"
    assert json.loads((tmp_path / "state.json").read_text()) == {"a": 1}
    assert (tmp_path / "state.json").stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize("content", ["", "{not json", "[1,2]"])
def test_corrupt_engine_state_starts_empty(tmp_path, content):
    (tmp_path / "engine.json").write_text(content)
    assert load_state(str(tmp_path / "engine.json")) == EngineState()


def test_daemon_survives_corrupt_engine_json(tmp_path):
    (tmp_path / "engine.json").write_text("")
    d = Daemon(str(tmp_path), mechanism_factory=lambda n: None, notifier=lambda m: None)
    assert d.engine.state == EngineState()


def test_control_fifo_does_not_block(tmp_path):
    os.mkfifo(str(tmp_path / "control.json"))
    d = Daemon(str(tmp_path), mechanism_factory=lambda n: None, notifier=lambda m: None)
    assert d._read_json("control.json") == {}


def test_override_with_timezone_rejected():
    with pytest.raises(ConfigError, match="override.until"):
        parse_config({"override": {"state": "pause", "until": "2026-12-18T10:00:00+01:00"}})
