# ShareSync Scheduler — design

Status: approved by owner (2026-12-18)

## 1. Intent

A DSM desktop app on NAS-A that pauses and resumes Synology Drive ShareSync
automatically, based on:

1. a weekly **schedule**, and
2. the **presence** of other devices on the network: whether a given IP address or
   hostname answers ping.

Development is open source on GitHub. The repository starts **private** and goes
public after the first reliable release.

The owner hasn't said exactly why they want this. My reading is that they want
ShareSync to stop using bandwidth and NAS resources when that would get in the way.
That reading isn't confirmed.

## 2. Facts about the target (verified read-only on NAS-A, 2026-12-18)

| Item | Value |
|---|---|
| DSM | 7.1.1-42962 |
| CPU / arch | Intel Atom C2538, x86_64 |
| Python | `/usr/bin/python3` = 3.8.12 (in the base system) |
| Drive Server package | `SynologyDrive` 3.2.2-23281 |
| ShareSync | **Not a separate package.** It ships inside `SynologyDrive` (`target/sharesync/`, `cloud-daemon.exe`, `cloud-monitor`) |
| ShareSync WebAPI | `SYNO.SynologyDriveShareSync.Connection` v1 has methods `list, get, test, auth, create, set, delete, unlink, pause, resume`. `SYNO.SynologyDriveShareSync.Session` v1 has `list, get, enable, disable, …` |
| CLI tools present | `/usr/syno/bin/synowebapi`, `/usr/syno/bin/synopkg` |
| Ping as non-root | **Fails.** `ping_group_range` = `1 0`, `/bin/ping` is not setuid |

**Verified 2026-12-18 (read-only spike step 1):** `sudo -n synowebapi --exec
api=SYNO.SynologyDriveShareSync.Connection method=list version=1` works as root
and returns `{data:{conn:[{id,server_name,status}], is_pause, total}, success}`.
On NAS-A there is 1 connection (id 5), `status: "pause"`, and `is_pause: true`
at the top level. The top-level flag suggests the pause in ShareSync's UI may be
**global** (all connections) rather than per connection. Still to check: does
`pause/resume` take a connection id at all? If not, per-connection rules in §7
shrink to one global state. With only 1 connection on NAS-A today, that makes
no practical difference.

**Verified 2026-12-18 (read-only, ShareSync's own UI code
`target/sharesync/ui/core.js`):** the UI calls `Connection.pause` and
`Connection.resume` (version 1) with `params:{id:<connection id>}`. So pause is
per connection. The top-level `is_pause` flag is probably a summary. Not yet
checked: the `synowebapi --exec` parameter syntax for `id`, and the effect of
the call. Neither pause nor resume has been called yet.

**Verified 2026-12-18 08:47–08:48 (spike A, owner-approved):**
- `sudo -n synowebapi --exec api=SYNO.SynologyDriveShareSync.Connection version=1 method=resume id=5` → stdout `{"httpd_restart":false,"success":true}`. `list` then showed conn 5 `status:"syncing"`, `is_pause:false`. `method=pause id=5` → `success:true`, and `list` showed `status:"pause"`, `is_pause:true`. Connection 5 was left paused, as found.
- **`success:true` is returned even for a connection id that doesn't exist** (`id=999`). So a call's success does not prove the effect. The app must re-read `list` after each pause/resume to confirm.
- synowebapi writes a diagnostic line (`[Line 285] Exec WebAPI: … runner=admin`) to stderr. stdout is pure JSON.
- `synopkg status SynologyDrive` prints JSON with `"status":"running"`, rc 0.
- `synodsmnotify [-c className] … user/group title msg`, where groups are written `@GROUPNAME`.

## 3. Goals

- G1. Pause and resume ShareSync **connections** (the pause feature ShareSync's own
  screen uses) through `SYNO.SynologyDriveShareSync.Connection.pause/resume`.
- G2. Presence targets: IP or hostname, checked by ICMP ping at a set interval,
  with debounce (N failed checks in a row = offline, M good checks in a row = online).
- G3. Presence rules: "while target T is online|offline → pause|allow" ShareSync
  (all connections or a chosen subset).
- G4. Weekly schedule: time windows per weekday in which ShareSync is allowed to run
  (or, the other way round, paused).
  Times are 24-hour `HH:MM` everywhere in the UI and config (owner, 2026-12-18:
  no AM/PM). A window's end is exclusive and may be `24:00` (end of the day).
- G5. A DSM desktop app (icon in the main menu) to edit targets, rules and schedule,
  and to see current state, why it's in that state, and a log.
- G6. Manual override: "pause until <time>", "run until <time>", "back to automatic".
- G7. Fallback when per-connection pause proves unreliable: a mode the user chooses.
  See §6.
- G8. Installable as a normal `.spk` through Package Center → Manual Install.
- G9. The app opens and works for a logged-in DSM administrator from the DSM main
  menu both on the LAN (http/https on the DSM ports) **and through QuickConnect**
  (relay or hole-punched), with no extra login and no extra port opened. Acceptance
  is a real open from each path, not a unit test. (Owner requirement, 2026-12-18,
  after the first install could not be opened.)

## 4. Non-goals

- No other Synology apps (Drive client sync, Hyper Backup, …) in v1.
- No presence detection by MAC address, ARP or DHCP leases in v1 (ping only, as
  asked).
- No publishing to the Synology Package Center catalogue.
- No support for DSM 6, and no other models are tested in v1. NAS-A is the
  reference target.

## 5. Anti-goals (a failure even if it "works")

- A1. **Never resume a connection the user paused by hand.** The app only resumes
  connections it paused itself, and it records which those are.
- A2. Never flap: no pause/resume cycling faster than the debounce and a minimum
  hold time allow.
- A3. Never delete, unlink or reconfigure ShareSync connections. The app may only
  call `list/get/pause/resume` (and, in fallback, `Session.enable/disable` or
  package stop/start).
- A4. Never store DSM passwords in plain text, and never write secrets to the log.
- A5. If the daemon crashes or is uninstalled, ShareSync must not stay paused
  forever without the user knowing. On stop or uninstall, resume what the app
  paused (configurable, default on).

## 6. Pause mechanisms (order of preference)

1. **Connection pause/resume** (primary): `SYNO.SynologyDriveShareSync.Connection`
   `pause` / `resume`. This matches ShareSync's own pause button.
2. **Session disable/enable** (fallback 1): turns off single synced folders. It's
   still inside ShareSync, but it has more side effects. Whether it's suitable is
   to be checked in the spike.
3. **Stop the whole service** (fallback 2, the owner's stated fallback):
   `synopkg stop/start SynologyDrive`. ⚠ Because ShareSync lives inside Drive
   Server, this **also stops Synology Drive for every Drive client and the Drive
   web portal**. It's offered only as an explicit opt-in mode with that warning in
   the UI.

Which mechanism is used is a setting. The default is 1.

## 7. Decision logic (my call, open to change)

Each evaluation tick (default every 30 s):

1. If a manual override is active and not expired → that state wins.
2. Otherwise ShareSync is **allowed to run** only if
   - every "allow only while …" condition (schedule windows, "allow only while T online") is true, **and**
   - no "pause while …" condition (pause windows, "pause while T online/offline") is true.
3. If the desired state differs from the state the app last applied, and the
   minimum hold time (default 2 min) has passed → apply it.

The status view shows which condition decided the state.

**Per-connection evaluation (builder's call).** The logic above runs separately
for each ShareSync connection. Only the rules that target that connection (or
"all") count. Hold time and status are tracked per connection, so rules that
overlap and disagree are settled by the same allow/pause logic within each
connection.

**Reconciling with manual changes (builder's call).** On every tick the daemon
reads the real state with `Connection.list/get` and compares it with its own
record of which connections it paused:
- If the user resumes a connection the app paused, the app treats that as a
  manual override for that connection. The override lasts until the desired state
  next changes, and the app does not pause it again before then.
- If a connection the app did not pause is paused, it belongs to the user. The
  app never resumes it (A1). If the user re-pauses a connection the app had
  paused, ownership passes to the user.

**Notification (builder's call).** Failed mechanism calls, a switch to a fallback
mechanism, and the daemon restarting after a crash each produce a log entry and
a DSM notification.

**How shutdown vs. stop is told apart (helper mode, 2026-12-18; inferred, not yet observed on a real shutdown):** DSM runs each package through a systemd unit (`pkgctl-<pkg>.service`, `ExecStop=synopkgctl stop`). The package's `start-stop-status stop` writes `control.json` `{"stop_requested": true}` only when `systemctl is-system-running` is not `stopping`. At shutdown the root daemon gets SIGTERM from systemd and exits without resuming. On a package stop it resumes what it paused and stays alive but idle, because the package user cannot restart a root process. It becomes active again when the package starts.

**Reboot/shutdown (builder's call).** Normal NAS shutdown does **not** resume
anything. Package stop from Package Center and uninstall do resume, as in A5.
Note: ShareSync is not part of this package and starts on boot before the
daemon does, so it may briefly run until the first tick. The app cannot fully
prevent that.

## 8. Architecture

The package is `ShareSyncScheduler` (repo and package name not final, see §11),
built for DSM 7.

- **Daemon** (Python 3.8, standard library only, so there are no dependencies to
  ship). It runs the tick loop, ping probes (`/bin/ping -c1 -W<t>` in a subprocess,
  run in parallel), decision logic, mechanism adapters, the state file and the log.
  It runs as **root**, because both ICMP ping and `synowebapi --exec` against
  ShareSync need root on this NAS (ping verified; webapi inferred).
- **UI**: a DSM 7 third-party app. It's an entry in the DSM main menu and desktop
  that opens a page served under `/webman/3rdparty/<pkg>/`. The page talks to a
  package CGI, which checks the logged-in DSM session (admin only) before it reads
  or writes config. The CGI sends commands to the daemon over a local Unix socket
  or by writing a file. It never calls ShareSync itself.
- **Config**: one JSON file in the package's var dir. The UI validates against a
  schema before writing, and the daemon reloads it when it changes.
- **Log**: a rotating file plus the last N events shown in the UI.

**Spike B result (verified 2026-12-18, owner-approved): launch mode = `helper`.**
- A manually installed package with `conf/privilege` `{"defaults":{"run-as":"root"}}` is **refused** by `synopkg install`: error code 319, "invalid package privilege content".
- The same package with `run-as: package` installs, starts and uninstalls cleanly. The `.spk` layout (uncompressed tar holding `INFO`, `package.tgz`, `conf/`, `scripts/`) is accepted. Its scripts run as user `<package>` (uid 268451 here), and ICMP ping fails as that user.
- `/var/packages/<pkg>/target` → `/volume1/@appstore/<pkg>`, and `/var/packages/<pkg>/var` → `/volume1/@appdata/<pkg>`.
- So the daemon runs as root from a DSM Task Scheduler boot-up task. The package itself (UI, CGI, scripts) runs as the package user and controls the daemon through `control.json`.

**Privilege risk (inferred, to be settled first):** DSM 7 normally runs
third-party packages as their own unprivileged user. If a root daemon isn't
possible for a manually installed package on 7.1.1, the fallback design is a small
root helper started by a DSM Task Scheduler "boot-up" task (run as root). The
installer would document it, and it would do only the allowed actions in A3.

## 9. Engineering

- Repo: GitHub, private at first, under the owner's account. Licence picked before
  the repo goes public.
- Tests: unit tests for decision logic, debounce, schedule (including windows that
  cross midnight) and config validation. The mechanism adapters are behind an
  interface, with a fake for tests. Tests run on the dev machine and in GitHub
  Actions.
- Build: a script that produces a `.spk` (tarball layout per the DSM 7 Developer
  Guide). The CI artifact is the `.spk`.
- Release: semantic versioning. The owner decides by hand when it is reliable enough to make the repo public (see §11).

## 10. First step: spike (throwaway)

Before building the product, with the owner's go-ahead for each step that changes
anything:

1. As root (the owner runs the commands, or approves a sudo route): `synowebapi
   --exec api=SYNO.SynologyDriveShareSync.Connection method=list version=1`.
   This is read-only.
2. Pause one agreed connection, check in ShareSync's UI that it shows paused,
   resume it, and check again.
3. Package a minimal DSM 7 `.spk` with a root-run script and see whether 7.1.1
   accepts it.

The spike results decide §6 and §8. They get written back into this document.

## 11. Owner decisions (2026-12-18)

- **Root helper:** accepted. If DSM 7.1.1 won't run the package daemon as root,
  the install includes a one-time root boot task in DSM Task Scheduler. It is
  limited to the actions in A3, ping, and the fallbacks the user turns on.
- **Root access for testing:** the owner adds a sudoers rule so `admin` can run
  only `/usr/syno/bin/synowebapi` and `/usr/syno/bin/synopkg` without a password.
  Any pause or resume during testing still needs the owner's approval of which
  connection to use.
- **Going public:** the owner decides by hand. There is no fixed soak rule. The
  event log is the evidence.
- **Licence:** MIT. **Repo/package name:** `synology-sharesync-scheduler`.
- **Why (unconfirmed):** still my reading (§1). It only affects defaults.
- **Override takes over hand pauses (added 2026-12-18):** pressing an override
  button is the owner's instruction to the app. Once per override, the app takes
  ownership of connections paused by hand (so "Run" resumes them) and drops any
  "user resumed" hold. Hand changes made after that are respected again (A1 still
  holds outside that one moment).
- **Access paths (added 2026-12-18):** the app must open from the DSM desktop on
  the LAN and through QuickConnect (G9). On first install, opening it failed; the
  cause is not yet confirmed.

## 12. Left to the builder

UI framework (plain HTML/JS, no build step, is preferred), the JSON schema
details, the log format, and the exact CGI mechanism, all within the constraints
above.
