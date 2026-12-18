import pytest

from sss.config import (
    ConfigError, Override, Rule, Target, Window, config_to_dict, default_config,
    load_config, parse_config,
)


def sample_dict():
    return {
        "enabled": True,
        "tick_seconds": 30,
        "min_hold_seconds": 120,
        "mechanism": "connection",
        "resume_on_stop": True,
        "targets": [{"id": "laptop", "host": "192.168.1.50"}],
        "rules": [
            {"id": "r1", "kind": "presence", "target": "laptop", "when": "online",
             "effect": "pause", "connections": "all"},
            {"id": "r2", "kind": "schedule", "effect": "allow_only", "connections": [5],
             "windows": [{"days": ["mon", "tue"], "start": "08:00", "end": "18:00"}]},
        ],
        "override": None,
    }


def test_default_config_is_safe():
    c = default_config()
    assert c.enabled is False
    assert c.tick_seconds == 30
    assert c.min_hold_seconds == 120
    assert c.mechanism == "connection"
    assert c.resume_on_stop is True
    assert c.targets == [] and c.rules == [] and c.override is None


def test_roundtrip():
    c = parse_config(sample_dict())
    assert c.targets[0] == Target(id="laptop", host="192.168.1.50")
    assert c.rules[1].windows[0] == Window(days=["mon", "tue"], start="08:00", end="18:00")
    assert parse_config(config_to_dict(c)) == c


def test_override_parsed():
    d = sample_dict()
    d["override"] = {"state": "pause", "until": "2026-12-18T10:00:00"}
    assert parse_config(d).override == Override(state="pause", until="2026-12-18T10:00:00")


@pytest.mark.parametrize("host", ["-f", "a;rm -rf /", "", "x" * 254, "host name", "$(id)", "a..b"])
def test_rejects_bad_host(host):
    d = sample_dict()
    d["targets"][0]["host"] = host
    with pytest.raises(ConfigError, match=r"targets\[0\]\.host"):
        parse_config(d)


@pytest.mark.parametrize("host", ["192.168.1.50", "laptop.lan", "fe80::1", "nas-a"])
def test_accepts_good_host(host):
    d = sample_dict()
    d["targets"][0]["host"] = host
    assert parse_config(d).targets[0].host == host


def test_rejects_unknown_target_reference():
    d = sample_dict()
    d["rules"][0]["target"] = "nope"
    with pytest.raises(ConfigError, match=r"rules\[0\]\.target"):
        parse_config(d)


def test_rejects_equal_start_end():
    d = sample_dict()
    d["rules"][1]["windows"][0]["end"] = "08:00"
    with pytest.raises(ConfigError, match=r"rules\[1\]\.windows\[0\]"):
        parse_config(d)


def test_rejects_bad_day():
    d = sample_dict()
    d["rules"][1]["windows"][0]["days"] = ["monday"]
    with pytest.raises(ConfigError, match=r"days"):
        parse_config(d)


@pytest.mark.parametrize("t", ["24:00", "7:5", "12:60", "ab:cd"])
def test_rejects_bad_time(t):
    d = sample_dict()
    d["rules"][1]["windows"][0]["start"] = t
    with pytest.raises(ConfigError, match=r"start"):
        parse_config(d)


def test_rejects_unknown_keys():
    d = sample_dict()
    d["targets"][0]["hots"] = "x"
    with pytest.raises(ConfigError, match=r"targets\[0\].*hots"):
        parse_config(d)


def test_presence_rule_requires_when():
    d = sample_dict()
    del d["rules"][0]["when"]
    with pytest.raises(ConfigError, match=r"rules\[0\]\.when"):
        parse_config(d)


def test_rejects_bad_mechanism():
    d = sample_dict()
    d["mechanism"] = "rm"
    with pytest.raises(ConfigError, match="mechanism"):
        parse_config(d)


def test_rejects_duplicate_ids():
    d = sample_dict()
    d["targets"].append({"id": "laptop", "host": "10.0.0.1"})
    with pytest.raises(ConfigError, match="duplicate"):
        parse_config(d)


def test_load_missing_returns_default(tmp_path):
    assert load_config(str(tmp_path / "none.json")) == default_config()


def test_end_may_be_2400():
    d = sample_dict()
    d["rules"][1]["windows"][0]["start"] = "00:00"
    d["rules"][1]["windows"][0]["end"] = "24:00"
    assert parse_config(d).rules[1].windows[0].end == "24:00"


@pytest.mark.parametrize("bad", ["24:00", "24:01", "25:00"])
def test_start_may_not_be_2400(bad):
    d = sample_dict()
    d["rules"][1]["windows"][0]["start"] = bad
    with pytest.raises(ConfigError, match=r"start"):
        parse_config(d)


@pytest.mark.parametrize("bad", ["24:01", "24:30", "7:00", "12:00 PM"])
def test_end_rejects_other_bad_times(bad):
    d = sample_dict()
    d["rules"][1]["windows"][0]["end"] = bad
    with pytest.raises(ConfigError, match=r"end"):
        parse_config(d)
