"""Backend for the DSM page. Runs as a CGI under the package user.

Routes (PATH_INFO after index.cgi):
  GET  /, /app.js, /app.css      the page itself
  GET  /api/status               daemon state + recent events
  GET  /api/config               current config
  POST /api/config               replace config (validated)
  POST /api/override             {"state": "run"|"pause"|null, "until": iso|null}
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from typing import Dict, Optional, Tuple

from . import __version__
from .config import ConfigError, config_to_dict, load_config, parse_config
from .daemon import EventLog
from .engine import atomic_write_json

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
}
MAX_BODY = 256 * 1024
Response = Tuple[int, Dict[str, str], bytes]


def _json(code: int, data) -> Response:
    return code, {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}, \
        json.dumps(data).encode("utf-8")


def _error(code: int, msg: str) -> Response:
    return _json(code, {"error": msg})


def _status(var_dir: str, now: float) -> dict:
    try:
        with open(os.path.join(var_dir, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    epoch = state.get("updated_epoch")
    tick = state.get("tick_seconds", 30)
    alive = isinstance(epoch, (int, float)) and now - epoch < 3 * tick and not state.get("clean_exit")
    return {
        "daemon_alive": bool(alive),
        "ui_version": __version__,
        "state": state,
        "events": EventLog(os.path.join(var_dir, "events.log")).tail(100),
    }


def _write_config(var_dir: str, data) -> Response:
    try:
        cfg = parse_config(data)
    except ConfigError as e:
        return _error(400, str(e))
    atomic_write_json(os.path.join(var_dir, "config.json"), config_to_dict(cfg))
    return _json(200, config_to_dict(cfg))


def handle(method: str, path: str, headers: Dict[str, str], body: bytes, user: Optional[str],
           is_admin: bool, var_dir: str, ui_dir: str, now: Optional[float] = None) -> Response:
    now = time.time() if now is None else now
    path = path or "/"
    # The page shell (fixed whitelist, no data) loads without a login check: in a
    # DSM 7 "url" window the browser has the session cookie but not the SynoToken,
    # and the page has to load before it can fetch the token. Everything under
    # /api/ needs both.
    if path in ASSETS:
        if method != "GET":
            return _error(405, "method not allowed")
        name, ctype = ASSETS[path]
        try:
            with open(os.path.join(ui_dir, name), "rb") as f:
                return 200, {"Content-Type": ctype, "Cache-Control": "no-cache"}, f.read()
        except OSError:
            return _error(404, "not found")
    if not user:
        return _error(401, "not logged in to DSM")
    if not is_admin:
        return _error(403, "administrators only")
    routes = {("GET", "/api/status"), ("GET", "/api/config"),
              ("POST", "/api/config"), ("POST", "/api/override")}
    if path not in {"/api/status", "/api/config", "/api/override"}:
        return _error(404, "not found")
    if (method, path) not in routes:
        return _error(405, "method not allowed")
    if method == "GET":
        if path == "/api/status":
            return _json(200, _status(var_dir, now))
        try:
            return _json(200, config_to_dict(load_config(os.path.join(var_dir, "config.json"))))
        except ConfigError as e:
            return _error(500, f"stored config is invalid: {e}")
    # POST: JSON only, plus a custom header a cross-site form cannot send.
    h = {k.lower(): v for k, v in headers.items()}
    if not h.get("content-type", "").startswith("application/json") or h.get("x-sss-request") != "1":
        return _error(403, "missing request headers")
    if len(body) > MAX_BODY:
        return _error(413, "request too large")
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return _error(400, "body is not valid JSON")
    if path == "/api/config":
        return _write_config(var_dir, data)
    # /api/override
    try:
        current = config_to_dict(load_config(os.path.join(var_dir, "config.json")))
    except ConfigError as e:
        return _error(500, f"stored config is invalid: {e}")
    if not isinstance(data, dict):
        return _error(400, "override must be an object")
    current["override"] = None if data.get("state") is None else \
        {"state": data.get("state"), "until": data.get("until")}
    return _write_config(var_dir, current)


# --- CGI glue (not unit-tested; exercised on the NAS) -----------------------

AUTH_CGI = "/usr/syno/synoman/webman/modules/authenticate.cgi"


def dsm_user() -> Optional[str]:
    """Logged-in DSM user, via DSM's documented authenticate.cgi."""
    # DSM 7's authenticate.cgi needs the session cookie and the SynoToken (CSRF
    # token). The page sends the token as the X-SYNO-TOKEN header; pass it on both
    # as that header and as the SynoToken query parameter.
    env = dict(os.environ)
    token = env.get("HTTP_X_SYNO_TOKEN", "")
    if token and re.fullmatch(r"[A-Za-z0-9._~-]{1,256}", token):
        env["QUERY_STRING"] = "SynoToken=" + token
    else:
        env.pop("HTTP_X_SYNO_TOKEN", None)
        env["QUERY_STRING"] = ""
    try:
        p = subprocess.run([AUTH_CGI], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           universal_newlines=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    user = p.stdout.strip()
    return user or None


def is_admin_user(user: str) -> bool:
    try:
        p = subprocess.run(["id", "-Gn", user], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           universal_newlines=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return "administrators" in p.stdout.split()


def cgi_main(var_dir: str, ui_dir: str) -> None:
    env = os.environ
    method = env.get("REQUEST_METHOD", "GET")
    path = env.get("PATH_INFO", "/")
    headers = {"content-type": env.get("CONTENT_TYPE", ""),
               "x-sss-request": env.get("HTTP_X_SSS_REQUEST", "")}
    try:
        length = min(int(env.get("CONTENT_LENGTH") or 0), MAX_BODY + 1)
    except ValueError:
        length = 0
    body = sys.stdin.buffer.read(length) if length > 0 else b""
    user = dsm_user()
    code, hdrs, out = handle(method, path, headers, body, user=user,
                             is_admin=bool(user) and is_admin_user(user),
                             var_dir=var_dir, ui_dir=ui_dir)
    w = sys.stdout.buffer
    w.write(f"Status: {code}\r\n".encode())
    for k, v in hdrs.items():
        w.write(f"{k}: {v}\r\n".encode())
    w.write(b"X-Content-Type-Options: nosniff\r\n\r\n")
    w.write(out)
    w.flush()
