# Acceptance — v0.1.0 on NAS-A (DSM 7.1.1-42962, Drive Server 3.2.2-23281)

Status: **PARTIALLY VALIDATED** (2026-12-18, 0.1.0-0007 installed). Owner steps 2, 4 and 5 below are NOT EXECUTED: device (ping) rules have not run on the NAS yet.

## Verified (by Claude, over SSH, owner-approved)

| Step | Result | Evidence |
|---|---|---|
| Spike A: Connection.pause/resume id=5 | PASS | resume → `status: syncing`, pause → `status: pause` (08:47–08:48); connection left paused as found |
| Spike B: run-as root refused | confirmed | synopkg install error 319 "invalid package privilege content" |
| Install .spk (run-as package) | PASS | `synopkg install` → installed; status running |
| Upgrade 0.1.0-0001 → 0002 → 0003 | PASS | config.json kept; postupgrade marker written; version 0.1.0-0003 |
| Boot task created (root, Boot-up) | PASS | `SYNO.Core.EventScheduler get` → owner {"0":"root"}, event bootup, enabled |
| Service runs as root from root-owned copy | PASS | `root … python3 -I /volume1/@ShareSyncScheduler-root/bin/sssd.py`; folder owned 0:0 |
| Service survives task end, ticks every 30 s | PASS | same pid after 2 min; state.json age < 30 s |
| Re-running the task replaces the service cleanly | PASS | events: "daemon exiting" 11:09:33 → "daemon started" 11:09:37 |
| Monitor-only default changes nothing | PASS | status: conn 5 paused, desired run, reason "monitor only: no rules"; no pause/resume calls |
| Upgrade to 0.1.0-0004 (SynoToken fix) + task run | PASS | synopkg → installed_and_started 0.1.0-0004; state.json version 0.1.0-0004, upgrade_pending False; events "daemon started" 16:43:33 |
| Owner opens app on LAN and via QuickConnect (0.1.0-0004) | PASS (owner) | owner report 2026-12-18: "QuickConnect works fine now and interface is functional" |
| Override takes over a hand pause (0.1.0-0005), real ShareSync | PASS | events 16:59:48 "took over nas-b for the manual override", 16:59:57 "resumed nas-b: manual override"; ShareSync list → status syncing, is_pause false |
| Schedule drives real pause/resume (owner's schedule) | PASS | events 17:52:35 "paused nas-b: rule SyncOn … outside schedule window", 22:47:58 resumed (override), 22:50:21 paused; owner: "start and stop seems to work" |
| 24-hour time boxes, 24:00 end (0.1.0-0006) | PASS (local browser, en-US locale) | boxes show 00:00/06:00/00:00/24:00; 25:00 and start 24:00 marked invalid; save stored end "24:00" |
| Upgrade no longer stops the service (0.1.0-0007 fix) | PARTIALLY VALIDATED | cause seen on NAS: /var/packages/ShareSyncScheduler rebuilt 22:58, old daemon quit silently (22:58:10, 23:00:17 "unexpected exit"); fix covered by test_var_link_rebuilt_during_upgrade_does_not_stop_daemon; on-NAS proof needs the next upgrade |
| Page shell public, API still locked | PASS | anonymous `index.cgi/` 200, `app.js` 200, `api/status` 401 |
| CGI rejects anonymous requests | PASS | `GET …/index.cgi/api/status` → 401 `{"error": "not logged in to DSM"}` |

## Owner steps (logged in to DSM)

1. Open **ShareSync Scheduler** from the DSM main menu: the page loads (checks the logged-in CGI path) and shows connection nas-b (#5).
   FAIL on 0.1.0-0003 (missing SynoToken); **PASS on 0.1.0-0004** (owner).
1b. Open it through **QuickConnect** (G9): **PASS on 0.1.0-0004** (owner: "QuickConnect works fine now").
2. Add a device you can switch on/off (phone/laptop IP) and a rule "Pause while <device> is online". Save. Within ~2 min the event log shows the device online/offline and "monitor only: …" decisions. **NOT EXECUTED.**
3. Tick **Control ShareSync**, save. Switch the device on/off: ShareSync pauses/resumes within about `3 × 30 s + 30 s`, at most once per 2 min. Check in ShareSync's own screen.
   PASS for **schedule** rules (owner, 2026-12-18, see table above); device rules NOT EXECUTED.
4. While the app holds a pause, resume conn 5 in ShareSync's own screen: the app must not pause it again until its rules change. **NOT EXECUTED.**
5. Stop the package in Package Center: what the app paused is resumed; your own pauses stay. **NOT EXECUTED.**
