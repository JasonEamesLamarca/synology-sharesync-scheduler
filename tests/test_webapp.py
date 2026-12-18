import json
import os

import pytest

from sss.config import config_to_dict, default_config
from sss.webapp import handle

H = {"content-type": "application/json", "x-sss-request": "1"}


@pytest.fixture
def dirs(tmp_path):
    var = tmp_path / "var"
    ui = tmp_path / "ui"
    var.mkdir()
    ui.mkdir()
    (ui / "index.html").write_text("<html>hi</html>")
    (ui / "app.js").write_text("console.log(1)")
    (ui / "secret.txt").write_text("no")
    return str(var), str(ui)


def call(dirs, method="GET", path="/api/status", body=b"", headers=None, user="admin", admin=True, now=1000.0):
    var, ui = dirs
    return handle(method, path, headers if headers is not None else dict(H), body,
                  user=user, is_admin=admin, var_dir=var, ui_dir=ui, now=now)


def js(resp):
    return json.loads(resp[2])


def test_requires_login(dirs):
    assert call(dirs, user=None)[0] == 401


def test_requires_admin(dirs):
    assert call(dirs, admin=False)[0] == 403


def test_serves_index_and_whitelisted_assets(dirs):
    code, headers, body = call(dirs, path="/")
    assert code == 200 and body == b"<html>hi</html>" and headers["Content-Type"].startswith("text/html")
    assert call(dirs, path="/app.js")[0] == 200
    assert call(dirs, path="/secret.txt")[0] == 404
    assert call(dirs, path="/../var/config.json")[0] == 404


def test_get_config_default(dirs):
    resp = call(dirs, path="/api/config")
    assert resp[0] == 200 and js(resp)["enabled"] is False


def test_post_config_validates(dirs):
    d = config_to_dict(default_config())
    d["targets"] = [{"id": "a", "host": "-f"}]
    resp = call(dirs, "POST", "/api/config", json.dumps(d).encode())
    assert resp[0] == 400 and "targets[0].host" in js(resp)["error"]
    assert not os.path.exists(os.path.join(dirs[0], "config.json"))


def test_post_config_atomic_write(dirs):
    d = config_to_dict(default_config())
    d["enabled"] = True
    resp = call(dirs, "POST", "/api/config", json.dumps(d).encode())
    assert resp[0] == 200
    assert json.load(open(os.path.join(dirs[0], "config.json")))["enabled"] is True
    assert os.listdir(dirs[0]) == ["config.json"]


def test_post_bad_json_400(dirs):
    assert call(dirs, "POST", "/api/config", b"{nope")[0] == 400


def test_post_without_csrf_header_403(dirs):
    resp = call(dirs, "POST", "/api/config", b"{}", headers={"content-type": "application/json"})
    assert resp[0] == 403
    resp = call(dirs, "POST", "/api/config", b"{}", headers={"content-type": "text/plain", "x-sss-request": "1"})
    assert resp[0] == 403


def test_status_reports_dead_daemon(dirs):
    resp = call(dirs)
    assert js(resp)["daemon_alive"] is False  # no state.json at all
    with open(os.path.join(dirs[0], "state.json"), "w") as f:
        json.dump({"updated_epoch": 900.0, "tick_seconds": 30, "status": []}, f)
    assert js(call(dirs, now=950.0))["daemon_alive"] is True
    assert js(call(dirs, now=1000.0))["daemon_alive"] is False  # older than 3 ticks


def test_status_includes_events(dirs):
    with open(os.path.join(dirs[0], "events.log"), "w") as f:
        f.write(json.dumps({"level": "info", "msg": "hello", "ts": "t"}) + "\n")
    assert js(call(dirs))["events"][-1]["msg"] == "hello"


def test_override_roundtrip(dirs):
    body = json.dumps({"state": "pause", "until": "2026-12-18T10:00:00"}).encode()
    assert call(dirs, "POST", "/api/override", body)[0] == 200
    assert js(call(dirs, path="/api/config"))["override"] == {"state": "pause", "until": "2026-12-18T10:00:00"}
    assert call(dirs, "POST", "/api/override", json.dumps({"state": None}).encode())[0] == 200
    assert js(call(dirs, path="/api/config"))["override"] is None
    assert call(dirs, "POST", "/api/override", json.dumps({"state": "explode"}).encode())[0] == 400


def test_unknown_route_404(dirs):
    assert call(dirs, path="/api/nope")[0] == 404
    assert call(dirs, "DELETE", "/api/config")[0] == 405


def test_status_reports_ui_version(dirs):
    from sss import __version__
    assert js(call(dirs))["ui_version"] == __version__


def test_page_shell_loads_without_login(dirs):
    # The page must load before it can fetch the DSM SynoToken; it holds no data.
    resp = call(dirs, path="/", user=None, admin=False)
    assert resp[0] == 200 and b"hi" in resp[2]
    assert call(dirs, path="/app.js", user=None, admin=False)[0] == 200


def test_api_still_requires_login_and_admin(dirs):
    for path in ("/api/status", "/api/config"):
        assert call(dirs, path=path, user=None, admin=False)[0] == 401
        assert call(dirs, path=path, admin=False)[0] == 403
    assert call(dirs, method="POST", path="/api/config", user=None, admin=False)[0] == 401


def test_non_whitelisted_file_never_served_anonymously(dirs):
    assert call(dirs, path="/secret.txt", user=None, admin=False)[0] in (401, 404)


def test_dsm_user_passes_synotoken_to_authenticate(monkeypatch):
    from sss import webapp
    seen = {}

    def fake_run(argv, **kw):
        seen["env"] = kw.get("env")
        class P: stdout = "admin\n"
        return P()

    monkeypatch.setattr(webapp.subprocess, "run", fake_run)
    monkeypatch.setenv("HTTP_COOKIE", "id=abc")
    monkeypatch.setenv("HTTP_X_SYNO_TOKEN", "tok123")
    monkeypatch.setenv("QUERY_STRING", "")
    assert webapp.dsm_user() == "admin"
    env = seen["env"]
    assert env["QUERY_STRING"] == "SynoToken=tok123"
    assert env["HTTP_X_SYNO_TOKEN"] == "tok123" and env["HTTP_COOKIE"] == "id=abc"


def test_dsm_user_rejects_odd_token(monkeypatch):
    from sss import webapp
    seen = {}

    def fake_run(argv, **kw):
        seen["env"] = kw.get("env")
        class P: stdout = ""
        return P()

    monkeypatch.setattr(webapp.subprocess, "run", fake_run)
    monkeypatch.setenv("HTTP_X_SYNO_TOKEN", "a&b=c")
    monkeypatch.setenv("QUERY_STRING", "x=1")
    assert webapp.dsm_user() is None
    assert seen["env"]["QUERY_STRING"] == ""
