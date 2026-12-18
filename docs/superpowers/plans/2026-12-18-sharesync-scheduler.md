# ShareSync Scheduler Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A DSM 7 package for NAS-A that pauses and resumes Synology Drive ShareSync connections automatically. It acts on a weekly schedule and on whether IP addresses or hostnames answer ping, and you set it up from a DSM desktop app.

**Architecture:** A Python 3.8, standard-library-only daemon runs as root. Every tick it reads a JSON config, probes targets, decides a desired state per connection, and applies it through `synowebapi` (pause/resume) or `synopkg` (fallback). A CGI-backed web page in the DSM main menu edits the config and shows the state. The CGI and the daemon talk only through files in the package var dir. Whether the daemon is started by the package itself or by a root task in DSM Task Scheduler is decided by Spike B.

**Tech Stack:** Python 3.8 (stdlib only on the NAS; `pytest` on the dev machine and in CI only), POSIX sh package scripts, plain HTML/CSS/JS (no build step), GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-18-sharesync-scheduler-design.md`

## Global Constraints

- Target: DSM 7.1.1-42962, x86_64, `/usr/bin/python3` = 3.8.12. Code must run on Python 3.8. Use `from __future__ import annotations` and `typing.List/Dict/Optional`, and no syntax newer than 3.8.
- No third-party runtime dependencies on the NAS.
- Package ID `ShareSyncScheduler` (my call: DSM package IDs are used as Unix user names and paths, so no hyphens). Display name "ShareSync Scheduler". Repo `synology-sharesync-scheduler`. MIT licence.
- `INFO`: `os_min_ver="7.0-40000"`, `arch="noarch"`, `dsmuidir="ui"`, `dsmappname="SYNO.SDS.ShareSyncScheduler"`.
- The only ShareSync API calls allowed are `SYNO.SynologyDriveShareSync.Connection` `list`, `get`, `pause`, `resume` (version 1, `params {id:<int>}` for pause/resume). The package fallback may only run `synopkg stop|start|status SynologyDrive` (anti-goal A3).
- Never resume a connection the app did not pause (A1). Never write passwords or secrets to logs (A4).
- Defaults: `tick_seconds=30`, `min_hold_seconds=120`, `mechanism="connection"`, `resume_on_stop=true`, and `enabled=false` on a fresh install (monitor only until the owner turns it on; my call, for safety).
- Var dir: `/var/packages/ShareSyncScheduler/var/`, holding `config.json`, `state.json`, `control.json`, `events.log`.
- Any step that changes ShareSync or installs anything on NAS-A needs the owner's explicit approval at that moment. Testing uses the temporary sudo rule (`sudo -n /usr/syno/bin/synowebapi …`).
- Tests: `uv run --python 3.8 --with pytest pytest -q`

## Review Focus

1. **Presence unknown at startup** (no target has reached its debounce threshold yet). Expect no change to any connection (`hold`), never a pause or resume decided by a missing value. Test in Task 5.
2. **Hostname that doesn't resolve, or ping not permitted.** This counts as "offline" for debounce, and the event log records the specific error once per state change, not every tick. Test in Task 4.
3. **A schedule window crossing midnight** (e.g. Fri 22:00–Sat 06:00), and `start == end` (rejected by validation). Test in Task 3.
4. **A config from the UI with a hostname such as `-f` or `a;rm`.** Validation rejects it in both the CGI and the daemon, because the CGI runs with lower privileges than the root daemon. Test in Task 2.
5. **The user resumes in ShareSync's own UI a connection the app paused**, or pauses one the app didn't. The app doesn't fight back and never resumes the user's pause. Test in Task 6.

---

### Task 0: Spike A — pause/resume through `synowebapi` (throwaway, needs owner approval)

**Files:**
- Modify: `docs/superpowers/specs/2026-12-18-sharesync-scheduler-design.md` (§2 results)

- [ ] **Step 1: Ask the owner** whether connection id 5 (currently paused, presumably by them) may be resumed and paused again. Do not continue without a yes.
- [ ] **Step 2: Resume.** Run `ssh nas-a 'sudo -n /usr/syno/bin/synowebapi --exec api=SYNO.SynologyDriveShareSync.Connection method=resume version=1 id=5'`. Expected: JSON with `"success":true`. If it returns an error code, retry with `id='5'` quoted and record which form works.
- [ ] **Step 3: Check.** Run the `list` call. Expected: conn 5 `status` is no longer `"pause"`. Record the exact status string (e.g. `"syncing"`, `"uptodate"`) and the value of `is_pause`.
- [ ] **Step 4: Pause.** Run the same call with `method=pause`. Expected: `success:true`, and `list` shows `status:"pause"`. Ask the owner to confirm in ShareSync's UI that it shows as paused.
- [ ] **Step 5: Record** the exact command forms, the output shapes, and every status string seen in spec §2. If pause or resume doesn't work, stop and bring that to the owner. The fallback order is spec §6. `Session.enable/disable` (fallback 1) is only investigated and added as a mechanism (`mechanism="session"`) if this step fails; otherwise it is left out of v1 (YAGNI).
- [ ] **Step 6: Commit**: `git commit -m "spec: record spike A results" -- docs/superpowers/specs/2026-12-18-sharesync-scheduler-design.md`

### Task 1: Spike B — can a manually installed package run as root? (throwaway, needs owner approval)

**Files:**
- Create: `spike/root-test/INFO`, `spike/root-test/conf/privilege`, `spike/root-test/scripts/start-stop-status`, `spike/root-test/build.sh`

- [ ] **Step 1: Build a minimal package** `RootTestSSS`: `INFO` with `package`, `version="0.0.1-0001"`, `os_min_ver="7.0-40000"`, `arch="noarch"`, `maintainer`, `description`; `conf/privilege` = `{"defaults":{"run-as":"root"}}`; `start-stop-status` with `start` writing `id -u` to `/tmp/roottest.out` and exit 0, `stop` exit 0, `status` exit 3. `build.sh` makes an empty `package.tgz`, then an uncompressed tar named `RootTestSSS.spk` with `INFO`, `package.tgz`, `scripts/`, `conf/` at its root. This layout is inferred from common practice. The Developer Guide pages read so far don't state it, so this spike also validates the format.
- [ ] **Step 2: Ask the owner** to install it through Package Center → Manual Install, or to approve `sudo -n /usr/syno/bin/synopkg install <path>`. Record the exact Package Center message.
- [ ] **Step 3: Check.** If it installed, start it and run `cat /tmp/roottest.out`. Expected `0` if root is allowed.
- [ ] **Step 4: Repeat with run-as package** and `conf/privilege` `"tool":[{"relpath":"bin/ping-test","user":"package","group":"package","capabilities":"cap_net_raw"}]` (the pattern Tailscale uses on NAS-A). This checks whether ping can work without root.
- [ ] **Step 5: Uninstall** the test package (owner approval). Record the outcome in spec §8 as **launch mode = `package-root`** (root allowed) or **`helper`** (root refused, so a Task Scheduler boot task runs `/var/packages/ShareSyncScheduler/target/bin/sss-daemon` as root). Delete `spike/` and commit the spec change.

### Task 2: Project skeleton and config model

**Files:**
- Create: `src/sss/__init__.py`, `src/sss/config.py`, `tests/test_config.py`, `tests/conftest.py`, `pyproject.toml` (pytest `pythonpath = ["src"]` only), `.github/workflows/ci.yml`

**Interfaces:**
- Produces:
  - `Target(id: str, host: str, interval_seconds: int = 30, timeout_seconds: int = 2, fail_threshold: int = 3, ok_threshold: int = 1)`
  - `Window(days: List[str], start: str, end: str)`: days ⊂ `mon..sun`, times `HH:MM`
  - `Rule(id: str, kind: str, effect: str, connections: Union[str, List[int]], target: Optional[str] = None, when: Optional[str] = None, windows: List[Window] = [])`: `kind ∈ {"presence","schedule"}`, `effect ∈ {"pause","allow_only"}`, `when ∈ {"online","offline"}` (presence only), `connections` is `"all"` or a list of ints
  - `Override(state: str, until: Optional[str])`: `state ∈ {"run","pause"}`, `until` ISO-8601 local time or None (= until cleared)
  - `Config(enabled: bool, tick_seconds: int, min_hold_seconds: int, mechanism: str, resume_on_stop: bool, targets: List[Target], rules: List[Rule], override: Optional[Override])`: `mechanism ∈ {"connection","package"}`
  - `parse_config(data: dict) -> Config` (raises `ConfigError(str)` with a field path such as `"targets[0].host"`), `load_config(path: str) -> Config` (missing file returns `default_config()`), `default_config() -> Config`, `config_to_dict(c: Config) -> dict`
  - All dataclasses frozen.

- [ ] **Step 1: Write failing tests** in `tests/test_config.py`:
  - `test_default_config_is_safe`: `default_config().enabled is False`, `tick_seconds == 30`, `min_hold_seconds == 120`, `mechanism == "connection"`, `resume_on_stop is True`.
  - `test_roundtrip`: `parse_config(config_to_dict(c)) == c` for a config with one target, one presence rule and one schedule rule.
  - `test_rejects_bad_host` parametrised over `["-f", "a;rm -rf /", "", "x"*254, "host name", "$(id)"]`, giving `ConfigError` mentioning `targets[0].host`. Accepts `"192.168.1.50"`, `"laptop.lan"`, `"fe80::1"`, `"nas-a"`. Rule: IPv4/IPv6 via `ipaddress`, or hostname labels `[A-Za-z0-9-]{1,63}` not starting with `-`, total ≤ 253.
  - `test_rejects_unknown_target_reference`, `test_rejects_equal_start_end`, `test_rejects_bad_day`, `test_rejects_bad_time` (`"24:00"`, `"7:5"`), `test_rejects_unknown_keys` (typo protection), `test_presence_rule_requires_when`.
- [ ] **Step 2: Run them** with `uv run --python 3.8 --with pytest pytest -q tests/test_config.py`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement `src/sss/config.py`.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Add CI** in `.github/workflows/ci.yml`: on push/PR, `actions/setup-python` with `python-version: "3.8"`, `pip install pytest`, `pytest -q`. Push and check the run is green with `gh run list --limit 1`.
- [ ] **Step 6: Commit**: "config model and validation, CI".

### Task 3: Weekly schedule

**Files:**
- Create: `src/sss/schedule.py`, `tests/test_schedule.py`

**Interfaces:**
- Consumes: `Window` (Task 2)
- Produces: `in_windows(windows: List[Window], now: datetime) -> bool` (`now` is naive local time)

- [ ] **Step 1: Write failing tests:**
  - `test_inside_simple`: Mon 08:00–18:00; Mon 12:00 → True, Mon 18:00 → False (end exclusive), Mon 08:00 → True.
  - `test_cross_midnight`: `days=["fri"]`, 22:00–06:00; Fri 23:00 → True, Sat 05:59 → True, Sat 06:00 → False, Fri 21:59 → False, Thu 23:00 → False. The `days` list refers to the day the window *starts*.
  - `test_sunday_to_monday_wrap`: `days=["sun"]`, 22:00–02:00; Mon 01:00 → True.
  - `test_empty_windows`: → False.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit**: "weekly schedule windows".

### Task 4: Presence probing with debounce

**Files:**
- Create: `src/sss/presence.py`, `tests/test_presence.py`

**Interfaces:**
- Consumes: `Target`
- Produces:
  - `ProbeResult(ok: bool, error: Optional[str])`
  - `ping(host: str, timeout_seconds: int, runner=subprocess.run) -> ProbeResult`: runs `["/bin/ping", "-c", "1", "-W", str(timeout_seconds), host]` with list args, no shell. rc 0 → ok. rc 1 → not ok, no error. Anything else → not ok, error = first line of stderr, truncated to 200 chars.
  - `class Debouncer: __init__(self, fail_threshold: int, ok_threshold: int)`, `update(self, ok: bool) -> Optional[bool]` (returns the current debounced state: None until a threshold is first reached, then True/False), `state` property
  - `class PresenceMonitor: __init__(self, targets: List[Target], probe=ping, clock=time.monotonic)`, `poll(self) -> Dict[str, Optional[bool]]` (probes only targets whose `interval_seconds` has elapsed, in parallel with `concurrent.futures.ThreadPoolExecutor`), `last_errors: Dict[str, Optional[str]]`, `changes(self) -> List[Tuple[str, Optional[bool], Optional[bool]]]` (target id, old, new since the previous call)

- [ ] **Step 1: Write failing tests:**
  - `test_debounce_offline_needs_3_failures`: thresholds (3,1); updates F,F → None; F → False; T → True; F,F → True; F → False.
  - `test_ping_rc_mapping`: a fake runner returning rc 0/1/2 (stderr `"ping: unknown host"`) gives ok/not-ok/not-ok with error `"ping: unknown host"`.
  - `test_ping_uses_list_args`: the fake runner gets argv exactly `["/bin/ping","-c","1","-W","2","192.168.1.50"]`, with `shell` not set.
  - `test_monitor_respects_interval`: a fake clock means a second poll within `interval_seconds` doesn't call probe again.
  - `test_unresolvable_counts_as_offline`: probe returns an error three times → state False, `last_errors[id]` set.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit**: "presence probing and debounce".

### Task 5: Decision logic

**Files:**
- Create: `src/sss/decide.py`, `tests/test_decide.py`

**Interfaces:**
- Consumes: `Config`, `Rule`, `in_windows`
- Produces:
  - `Decision(state: str, reason: str)`: `state ∈ {"run","pause","hold"}`
  - `decide(conn_id: int, config: Config, presence: Dict[str, Optional[bool]], now: datetime) -> Decision`

Algorithm (spec §7). Use only rules whose `connections == "all"` or that contain `conn_id`.

```
if override active (until is None or now < until): return Decision(override.state, "manual override")
if no applicable rules: return Decision("run", "no rules")
for each rule: cond = in_windows(...) for schedule; presence[target] == (when == "online") for presence,
               or UNKNOWN if presence[target] is None
if any rule has cond UNKNOWN and its outcome could change the result: return Decision("hold", "waiting for <target>")
pause_hits  = [r for r in rules if r.effect == "pause" and cond]
allow_miss  = [r for r in rules if r.effect == "allow_only" and not cond]
if pause_hits or allow_miss: return Decision("pause", first matching rule id + plain description)
return Decision("run", "all conditions allow")
```

"Could change the result" means: if the result is already `pause` from known rules, an unknown rule doesn't matter. Otherwise unknown → hold.

- [ ] **Step 1: Write failing tests:**
  - `test_no_rules_runs`
  - `test_pause_while_online`: presence `{"laptop": True}` → pause, reason contains rule id
  - `test_allow_only_schedule_outside`: outside window → pause; inside → run
  - `test_combination`: inside window plus laptop online with a pause rule → pause
  - `test_unknown_presence_holds`: `{"laptop": None}` → hold (Review Focus 1)
  - `test_unknown_ignored_when_already_paused`: schedule outside (pause) + unknown presence → pause
  - `test_override_wins_until_expiry`: override pause until 10:00; 09:59 → pause "manual override", 10:00 → falls through to the rules
  - `test_rule_scoped_to_other_connection_ignored`: rule with `connections=[7]`, deciding for conn 5 → run
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit**: "decision logic".

### Task 6: Mechanisms and engine (ownership, reconcile, hold time)

**Files:**
- Create: `src/sss/mechanisms.py`, `src/sss/engine.py`, `tests/test_mechanisms.py`, `tests/test_engine.py`

**Interfaces:**
- Consumes: `decide`, `Decision`, `Config`
- Produces:
  - `ConnState(id: int, name: str, paused: bool)`; `MechanismError(Exception)`
  - `class Mechanism(Protocol)`: `list(self) -> List[ConnState]`, `pause(self, conn_id: int) -> None`, `resume(self, conn_id: int) -> None`
  - `ConnectionMechanism(runner=subprocess.run, argv_prefix: List[str] = [])`: calls `argv_prefix + ["/usr/syno/bin/synowebapi","--exec","api=SYNO.SynologyDriveShareSync.Connection","method=<m>","version=1", "id=<n>"]` (use the `id` form found in Spike A). It parses stdout JSON, `success != true` → `MechanismError` with the error code, and `paused = status == "pause"`. `argv_prefix=["sudo","-n"]` is used only for dev testing.
  - `PackageMechanism(runner=subprocess.run)`: one pseudo-connection `id=0, name="Synology Drive Server (whole package)"`. `paused` = `synopkg status SynologyDrive` reports not running. pause/resume → `synopkg stop|start SynologyDrive`. Before the first stop, `engine` must have logged the warning "stops Synology Drive for all clients".
  - `FakeMechanism(conns: List[ConnState])` for tests, recording calls
  - `EngineState(owned: Set[int], user_hold: Dict[int, str], last_change: Dict[int, float])`, with `load_state(path) -> EngineState` and `save_state(path, st)` (atomic write: temp file then `os.replace`, mode 0644)
  - `class Engine: __init__(self, mechanism, state: EngineState, clock=time.time, log=callable(event: dict))`, `tick(self, config: Config, presence: Dict[str, Optional[bool]], now: datetime) -> List[dict]` (status per connection: `{"id","name","paused","desired","reason","owned"}`), `release_all(self) -> None` (resumes every id in `owned`; used on stop/uninstall)

Reconcile rules (spec §7), per connection each tick:
1. `list()` gives the real state.
2. The connection is in `owned` but not paused in reality → the user resumed it: remove it from `owned`, add it to `user_hold`, log `"user resumed <name>; leaving it alone until rules change"`.
3. A connection id in `user_hold` (value = the decision state when it was added): skip it until its `Decision.state` differs from that value, then remove it from `user_hold`.
4. `decision = decide(...)`. On `hold`, do nothing.
5. On `pause`, if not paused and `now - last_change >= min_hold_seconds`: call `pause`, add to `owned`, log.
6. On `run`, if paused and the id is in `owned` and the hold time has passed: call `resume`, remove from `owned`, log. If the connection is paused but not in `owned`, never resume it (A1). The status reason becomes "paused by user".
7. `config.enabled == False`: compute and report only, call nothing (monitor mode). The reason gets the prefix "monitor only:".
8. `MechanismError`: log at level error and keep going. Don't change `owned`.

- [ ] **Step 1: Write failing tests** (`test_mechanisms.py`, fake runner returning the recorded Spike A output):
  - `test_list_parses_status`, `test_pause_argv` (exact argv), `test_error_raises` (`{"success":false,"error":{"code":401}}` → `MechanismError` containing `401`), `test_package_mechanism_argv`
- [ ] **Step 2: Write failing tests** (`test_engine.py`, `FakeMechanism`):
  - `test_pauses_and_owns`
  - `test_never_resumes_user_pause` (paused, not owned, decision run → no resume call; reason "paused by user") (Review Focus 5)
  - `test_user_resume_is_respected` (owned and running in reality → no re-pause until the decision changes to run and back to pause) (Review Focus 5)
  - `test_min_hold_blocks_flapping` (pause at t=0; run decision at t=60 → no call; at t=120 → resume)
  - `test_monitor_mode_makes_no_calls`
  - `test_mechanism_error_logged_state_unchanged`
  - `test_release_all_resumes_only_owned`
  - `test_state_roundtrip_atomic`
- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run them.** Expected: PASS.
- [ ] **Step 6: Live read-only check**: `python3 -c` with `ConnectionMechanism(argv_prefix=["sudo","-n"]).list()` over ssh on NAS-A (copy `src/` to `/tmp` on the NAS) shows conn 5. Don't call pause/resume here.
- [ ] **Step 7: Commit**: "mechanisms and engine".

### Task 7: Daemon

**Files:**
- Create: `src/sss/daemon.py`, `package/bin/sss-daemon` (sh: `exec /usr/bin/python3 -I /var/packages/ShareSyncScheduler/target/lib/sss/daemon.py "$@"`, with `PYTHONPATH` set to the package's lib dir), `tests/test_daemon.py`

**Interfaces:**
- Consumes: everything above
- Produces:
  - `run(var_dir: str, mechanism_factory, stop_event: threading.Event, clock, sleep) -> None`
  - `main(argv) -> int` with `--var-dir` (default `/var/packages/ShareSyncScheduler/var`) and `--once` (one tick, for tests and debugging)
  - Files written: `state.json` (EngineState plus `status` list plus `presence` dict plus `updated_at`), `events.log` (JSON lines; rotate at 1 MiB, keep 3; mode 0644)
  - `control.json`, read each tick: `{"stop_requested": bool}`. When true and `resume_on_stop` is set: `release_all()`, write `{"stopped": true}` into `state.json` and exit 0. Package stop and uninstall use this in helper mode.
  - SIGTERM (package-root mode stop) → same as `stop_requested`.
  - Design §7 says a NAS shutdown must *not* resume, but DSM stops packages at shutdown through the same stop path. No reliable way to tell the two apart is known yet. Step 1 settles it, and the daemon takes `is_shutdown: Callable[[], bool]` (default returns False) so the answer plugs in without other changes.
  - Notifications: on a mechanism error, a mechanism fallback, or a start after an unclean exit (the previous `state.json` lacks `"stopped": true`), run `/usr/syno/bin/synodsmnotify -c SYNO.SDS.ShareSyncScheduler @administrators "ShareSync Scheduler" "<message>"`. **Verify the argument form on NAS-A first** with `synodsmnotify --help` (it exists, setuid; usage not yet read).
  - Config reload: re-read `config.json` when its mtime changes. An invalid config keeps the last good one and logs the `ConfigError` text.

- [ ] **Step 1: Find out** (read-only on NAS-A) how a package can tell a shutdown from a package stop. Check whether `/usr/syno/etc/rc.d` or `/var/run` hold a shutdown marker, and how `start-stop-status stop` is called at shutdown. If nothing reliable turns up, the default is **resume on any stop** (the safer failure, which matches A5) and the owner is told that a reboot briefly resumes. Record the result in spec §7.
- [ ] **Step 2: Write failing tests** with a temp var dir, `FakeMechanism`, fake clock and `--once`:
  - `test_once_writes_state_and_event`
  - `test_invalid_config_keeps_last_good`
  - `test_stop_requested_releases_and_exits`
  - `test_unclean_previous_run_notifies` (notifier injected as a callable)
  - `test_log_rotation_at_1mib`
- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run them.** Expected: PASS.
- [ ] **Step 6: Commit**: "daemon loop, state files, notifications".

### Task 8: Web UI and CGI

**Files:**
- Create: `src/sss/webapp.py`, `package/ui/index.cgi`, `package/ui/index.html`, `package/ui/app.js`, `package/ui/app.css`, `package/ui/config`, `package/ui/images/icon_{16,24,32,48,64,72,256}.png`, `tests/test_webapp.py`

**Interfaces:**
- Consumes: `parse_config`, `config_to_dict`, state file format (Task 7)
- Produces:
  - `handle(method: str, query: Dict[str,str], headers: Dict[str,str], body: bytes, user: Optional[str], is_admin: bool, var_dir: str) -> Tuple[int, Dict[str,str], bytes]`
  - Routes (by `?action=`):
    - `GET status` returns `state.json`, the last 100 events, and whether the daemon is alive (`updated_at` within 3 × tick)
    - `GET config`
    - `POST config` with a JSON body: validate, then write atomically. 400 with the `ConfigError` text if invalid.
    - `POST override` with `{"state":"run"|"pause"|null,"until":...}`
  - Auth: `index.cgi` runs `/usr/syno/synoman/webman/modules/authenticate.cgi` (documented in the Developer Guide; prints the user name or nothing). `is_admin` = `"administrators"` in the output of `id -Gn <user>`. Not logged in → 401; not admin → 403.
  - CSRF: POST requires `Content-Type: application/json` and a `X-SSS-Request: 1` header, otherwise 403.
  - `package/ui/config`: `{".url":{"SYNO.SDS.ShareSyncScheduler":{"type":"url","title":"ShareSync Scheduler","icon":"images/icon_{0}.png","url":"webman/3rdparty/ShareSyncScheduler/index.cgi/","urlTarget":"_syno_sss"}}}` (shape copied from the Tailscale package on NAS-A)
  - Page: a status header (each connection: running/paused, reason, owned by app/user), override buttons ("Pause for 1 h / 4 h / until I resume", "Run for 1 h", "Back to automatic"), an editable target list, an editable rule list (presence: target / online|offline / pause|allow only / connections; schedule: day checkboxes, start/end, pause|allow only), a mechanism selector (the package option shows the warning "Stops Synology Drive for all Drive clients and the web portal"), an enable toggle, and the event log. Plain JS with `fetch`, and no external CDN (the NAS may be offline).

- [ ] **Step 1: Write failing tests**: `test_requires_login` (401), `test_requires_admin` (403), `test_post_config_validates` (bad host → 400 with `targets[0].host`), `test_post_without_csrf_header_403`, `test_post_config_atomic_write`, `test_status_reports_dead_daemon`, `test_override_roundtrip`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `webapp.py`, and a thin `index.cgi` (python3 shebang, reads the CGI env, calls `handle`, prints headers and body).
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Render the page locally** (`python3 -m http.server` with a stub CGI or static fixtures) in Playwright. Screenshot it and check the empty, normal and error states.
- [ ] **Step 6: Commit**: "web UI and CGI".

### Task 9: Package build and scripts

**Files:**
- Create: `package/INFO.in`, `package/conf/privilege`, `package/scripts/{start-stop-status,preinst,postinst,preuninst,postuninst,preupgrade,postupgrade}`, `package/PACKAGE_ICON.PNG`, `package/PACKAGE_ICON_256.PNG`, `tools/build_spk.sh`, `tests/test_build.sh`, `docs/INSTALL.md`

**Interfaces:**
- Consumes: the launch mode from Spike B
- Produces: `dist/ShareSyncScheduler-<version>.spk`. `package.tgz` holds `bin/`, `lib/sss/*.py`, `ui/`.

- [ ] **Step 1: Write `tests/test_build.sh`.** It builds, then checks with `tar -tf` that the `.spk` contains `INFO`, `package.tgz`, `scripts/start-stop-status` and `conf/privilege`, that `INFO` has all six required fields, that `package.tgz` contains `lib/sss/daemon.py` and `ui/index.cgi`, and that every script is executable.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement** the scripts for the launch mode Spike B chose.
  - **package-root:** `privilege` run-as root; `start-stop-status start` launches `bin/sss-daemon` with a pid file in `var/`; `stop` sends SIGTERM and waits ≤ 30 s; `status` uses the exit codes from the guide (0 running, 3 not running).
  - **helper:** `privilege` run-as package; `start` clears `control.json`'s `stop_requested`; `stop` sets it and waits ≤ 30 s for `state.json` `"stopped": true`; `status` = 0 if `state.json` `updated_at` is fresh, else 3. `docs/INSTALL.md` gives the exact Task Scheduler steps (Triggered task → Boot-up → user root → command `/var/packages/ShareSyncScheduler/target/bin/sss-daemon`), and the UI shows "helper not running" when the daemon is dead.
  - Both modes: `preuninst` does a stop with release; `postinst` writes `default_config()` only if `config.json` is missing (an upgrade keeps the config).
- [ ] **Step 4: Run** `tests/test_build.sh`. Expected: PASS. Add it to CI.
- [ ] **Step 5: Commit**: "package build".

### Task 10: Install on NAS-A and acceptance (needs owner approval at each step)

**Files:**
- Create: `docs/ACCEPTANCE.md` (the results)

- [ ] **Step 1: The owner installs** `dist/*.spk` through Package Center → Manual Install (and, in helper mode, adds the boot task following `docs/INSTALL.md`). Expected: the app icon is in the main menu, the page loads, the status shows conn 5, and the mode is "monitor only".
- [ ] **Step 2: Monitor mode for 1 h** with one presence target (a device the owner picks) and one schedule rule. The event log shows the decisions, and no pause or resume calls.
- [ ] **Step 3: The owner turns on `enabled`.** Toggle the device off and on. Expected: pause and resume follow within `fail_threshold × interval + tick` and with `min_hold_seconds` respected. Check in ShareSync's UI.
- [ ] **Step 4: Resume by hand in ShareSync's UI** while the app holds a pause. Expected: the app doesn't re-pause; the status shows "user resumed".
- [ ] **Step 5: Stop the package** in Package Center. Expected: the connections the app paused are resumed and the user's pauses stay.
- [ ] **Step 6: Record** the results, with timestamps and event-log excerpts, in `docs/ACCEPTANCE.md`. Tag `v0.1.0` and attach the `.spk` to a GitHub release (private repo). Remind the owner to remove `/etc/sudoers.d/sharesync-scheduler-test`.
- [ ] **Step 7: Commit**: "acceptance results v0.1.0".
