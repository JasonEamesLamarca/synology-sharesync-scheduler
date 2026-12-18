# synology-sharesync-scheduler

A Synology DSM 7 package that pauses and resumes Synology Drive ShareSync
automatically, based on a weekly schedule and on whether other devices
(IP addresses or hostnames) answer ping.

**Status:** v0.1.0 release candidate. Tested on one NAS only (DSM 7.1.1-42962,
Drive Server 3.2.2). See [acceptance](docs/ACCEPTANCE.md) for what was tested
and how.

## What it does

- **Schedule rules:** weekly time windows, "allow only while" or "pause while".
  Times are 24-hour `HH:MM`; an end time of `24:00` means midnight.
- **Device rules:** "pause (or allow only) while device X is online/offline",
  checked by ping with debounce.
- **Manual override:** pause for 1 h / 4 h / until resumed, run for 1 h, or
  back to automatic. Pressing an override also takes over connections you
  paused by hand.
- **Respects your hand changes:** it never resumes a connection you paused by
  hand (except when you press an override), and it leaves a connection you
  resumed by hand alone until its rules change.
- **Monitor-only mode** (the default): shows what it would do, changes nothing.
- **Stopping the package** resumes what the app paused; a NAS shutdown does not.
- Opens from the DSM main menu, on the LAN and through QuickConnect. Only DSM
  administrators can see or change settings.

It pauses ShareSync *connections* (the same pause as ShareSync's own screen).
A fallback mode stops the whole Synology Drive Server package; it is off by
default because it stops Drive for every client.

## Install

DSM 7 does not let a manually installed package run as root, so a one-time
Task Scheduler boot-up task starts the background service. See
[INSTALL](docs/INSTALL.md). After each upgrade, run that task once (the app
shows a banner until you do).

## Develop

```sh
uv run -q --python 3.8 --with pytest pytest -q   # unit tests (Python 3.8 = DSM's)
sh tests/test_build.sh                           # package build check
sh tools/build_spk.sh 0.1.0-0001                 # build dist/*.spk
```

Design: [docs/superpowers/specs/2026-12-18-sharesync-scheduler-design.md](docs/superpowers/specs/2026-12-18-sharesync-scheduler-design.md).

Licensed under the [MIT License](LICENSE).
