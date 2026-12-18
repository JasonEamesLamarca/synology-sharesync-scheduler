"""Local preview of the UI (no DSM): serves webapp.handle as an admin user.

usage: python3 tools/dev_server.py VAR_DIR [PORT]
"""
import http.server
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from sss.webapp import handle  # noqa: E402

VAR = sys.argv[1]
UI = os.path.join(os.path.dirname(__file__), "..", "package", "ui")
PREFIX = "/webman/3rdparty/ShareSyncScheduler/index.cgi"


class H(http.server.BaseHTTPRequestHandler):
    def _go(self):
        path = self.path.split("?")[0]
        if not path.startswith(PREFIX):
            self.send_response(302); self.send_header("Location", PREFIX + "/"); self.end_headers(); return
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        code, hdrs, out = handle(self.command, path[len(PREFIX):] or "/", dict(self.headers), body,
                                 user="admin", is_admin=True, var_dir=VAR, ui_dir=UI)
        self.send_response(code)
        for k, v in hdrs.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = _go


http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2]) if len(sys.argv) > 2 else 8765), H).serve_forever()
