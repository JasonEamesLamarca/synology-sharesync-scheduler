"""Ways to pause and resume ShareSync."""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, replace
from typing import Callable, Dict, List, Optional

SYNOWEBAPI = "/usr/syno/bin/synowebapi"
SYNOPKG = "/usr/syno/bin/synopkg"
API = "SYNO.SynologyDriveShareSync.Connection"


class MechanismError(Exception):
    pass


@dataclass(frozen=True)
class ConnState:
    id: int
    name: str
    paused: bool


class ConnectionMechanism:
    """Per-connection pause/resume, the same call ShareSync's own UI makes."""

    def __init__(self, runner=subprocess.run, argv_prefix: Optional[List[str]] = None,
                 sleep: Callable[[float], None] = time.sleep, verify_attempts: int = 5):
        self._run = runner
        self._prefix = list(argv_prefix or [])
        self._sleep = sleep
        self._attempts = verify_attempts

    def _call(self, method: str, conn_id: Optional[int] = None) -> dict:
        argv = self._prefix + [SYNOWEBAPI, "--exec", f"api={API}", f"method={method}", "version=1"]
        if conn_id is not None:
            argv.append(f"id={int(conn_id)}")
        try:
            p = self._run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            raise MechanismError(f"{method}: could not run synowebapi: {e}")
        try:
            out = json.loads(p.stdout)
        except (TypeError, ValueError):
            raise MechanismError(f"{method}: unexpected output from synowebapi (exit {p.returncode})")
        if out.get("success") is not True:
            code = (out.get("error") or {}).get("code")
            raise MechanismError(f"{method}: ShareSync API error code {code}")
        return out

    def list(self) -> List[ConnState]:
        data = self._call("list").get("data") or {}
        try:
            return [ConnState(id=int(c["id"]), name=str(c.get("server_name", "")),
                              paused=c.get("status") == "pause") for c in data.get("conn", [])]
        except (KeyError, TypeError, ValueError):
            raise MechanismError("list: unexpected data shape")

    def _set(self, method: str, conn_id: int, want_paused: bool) -> None:
        self._call(method, conn_id)
        # The API reports success even for ids that do not exist, so confirm.
        for i in range(self._attempts):
            for c in self.list():
                if c.id == conn_id and c.paused == want_paused:
                    return
            self._sleep(1)
        raise MechanismError(f"{method} {conn_id}: did not take effect")

    def pause(self, conn_id: int) -> None:
        self._set("pause", conn_id, True)

    def resume(self, conn_id: int) -> None:
        self._set("resume", conn_id, False)


class PackageMechanism:
    """Fallback: stop/start the whole Synology Drive Server package."""

    PACKAGE = "SynologyDrive"
    NAME = "Synology Drive Server (whole package)"

    def __init__(self, runner=subprocess.run, argv_prefix: Optional[List[str]] = None):
        self._run = runner
        self._prefix = list(argv_prefix or [])

    def _pkg(self, action: str):
        argv = self._prefix + [SYNOPKG, action, self.PACKAGE]
        try:
            return self._run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             universal_newlines=True, timeout=300)
        except (OSError, subprocess.SubprocessError) as e:
            raise MechanismError(f"synopkg {action}: {e}")

    def list(self) -> List[ConnState]:
        p = self._pkg("status")
        try:
            status = json.loads(p.stdout).get("status")
        except (TypeError, ValueError):
            raise MechanismError("synopkg status: unexpected output")
        return [ConnState(id=0, name=self.NAME, paused=status != "running")]

    def pause(self, conn_id: int) -> None:
        if self._pkg("stop").returncode != 0:
            raise MechanismError("synopkg stop SynologyDrive failed")

    def resume(self, conn_id: int) -> None:
        if self._pkg("start").returncode != 0:
            raise MechanismError("synopkg start SynologyDrive failed")


class FakeMechanism:
    """In-memory mechanism for tests."""

    def __init__(self, conns: List[ConnState]):
        self.conns: Dict[int, ConnState] = {c.id: c for c in conns}
        self.calls: List[tuple] = []
        self.fail_on: Optional[str] = None

    def list(self) -> List[ConnState]:
        if self.fail_on == "list":
            raise MechanismError("list: fake failure")
        return list(self.conns.values())

    def _set(self, method: str, conn_id: int, paused: bool) -> None:
        if self.fail_on == method:
            raise MechanismError(f"{method}: fake failure")
        self.calls.append((method, conn_id))
        self.conns[conn_id] = replace(self.conns[conn_id], paused=paused)

    def pause(self, conn_id: int) -> None:
        self._set("pause", conn_id, True)

    def resume(self, conn_id: int) -> None:
        self._set("resume", conn_id, False)
