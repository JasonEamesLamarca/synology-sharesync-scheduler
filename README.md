# ShareSync Scheduler for Synology DSM 7

**Pause and resume Synology Drive ShareSync automatically: on a weekly schedule,
or when devices on your network come and go.**

ShareSync keeps folders in sync between two Synology NAS units. It has a pause
button, but no schedule and no way to react to what else is happening on your
network. ShareSync Scheduler adds both, as a normal DSM app with its own icon in
the main menu.

Typical uses:

- **Sync only at night and at weekends**, so the link between sites (or your
  upload bandwidth) is free during working hours.
- **Pause while a device is online**: a gaming PC, a work laptop on a video
  call, a TV streaming in 4K. It resumes when the device goes away.
- **Sync only while a device is present**, for example only while the remote
  site's router answers.

![ShareSync Scheduler: current state, devices, rules, settings and event log](docs/images/full-page.png)

> Screenshot from the local preview with sample data (two connections, two devices).

## How it decides

Every 30 seconds (configurable) it works out, per ShareSync connection:

1. A **manual override** (pause for 1 h, 4 h or until you resume; run for 1 h)
   wins over everything until it expires.
2. Otherwise ShareSync may run only when **every "allow only while" rule is
   true** and **no "pause while" rule is true**.
3. If a rule depends on a device whose state is not known yet, it **holds**: it
   changes nothing.

![Rules: a schedule rule and a device rule](docs/images/rules.png)

- **Schedule rules:** weekly windows, 24-hour `HH:MM`. A window may cross
  midnight, and an end time of `24:00` means the end of the day.
- **Device rules:** "while *device* is online/offline". Devices are checked by
  ping (IP address or hostname), with debounce: a device counts as offline only
  after 3 missed replies in a row (configurable).

## It stays out of your way

These are design rules (anti-goals), each covered by tests:

- **Your hand changes win.** If you pause a connection yourself in ShareSync,
  the app never resumes it. If you resume a connection the app had paused, the
  app leaves it alone until its rules change. The one exception: pressing an
  override button in the app hands control back to the app.
- **No flapping.** At most one change per connection per 2 minutes
  (configurable), on top of the ping debounce.
- **Monitor-only by default.** After installing, it only logs what it *would*
  do. You switch on **Control ShareSync** when the log looks right.
- **Clean exit.** Stopping or uninstalling the package resumes what the app
  paused. A NAS shutdown or reboot does not (so a reboot never starts a sync
  you didn't want).
- **Admins only.** Only DSM administrators can see or change anything. It opens
  from the DSM main menu on the LAN and through QuickConnect.

![Now: each connection with its state, what the rules want, and why](docs/images/status.png)

## Install

Download the `.spk` from [Releases](../../releases), then:

1. **Package Center → Manual Install** → choose the `.spk`.
2. **Control Panel → Task Scheduler**: add the one-time boot-up task described
   in [docs/INSTALL.md](docs/INSTALL.md) and click **Run**. This step exists because DSM 7 doesn't let manually installed packages run as root,
   and pausing ShareSync and pinging both need root.
3. Open **ShareSync Scheduler** from the main menu, add devices and rules, and
   switch on **Control ShareSync**.

After each upgrade, click **Run** on the task once more; the app reminds you.

**Requirements:** DSM 7.0 or newer (tested on DSM 7.1.1), Synology Drive Server
with at least one ShareSync connection. No extra packages: it uses DSM's
built-in Python 3.

## Status

**v0.1.0, pre-release.** It runs on one NAS (DSM 7.1.1-42962, Drive Server
3.2.2), where the schedule rules, manual overrides and access over LAN and
QuickConnect have been checked against real ShareSync.

These parts aren't tested on real hardware yet:

- device (ping) rules;
- leaving alone a connection you resumed by hand;
- releasing pauses when the package is stopped;
- a full reboot.

Details are in [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md). Reports from other
models and DSM versions are very welcome: please open an issue.

## Learn more

- [docs/CONCEPT.md](docs/CONCEPT.md): how it works (architecture, decision
  logic, safety)
- [docs/INSTALL.md](docs/INSTALL.md): install, upgrade, uninstall
- [Design document](docs/superpowers/specs/2026-12-18-sharesync-scheduler-design.md):
  the full design, with goals, anti-goals and verified facts about DSM

## Develop

Plain Python 3.8 (DSM's version) with no third-party runtime dependencies, and
a plain HTML/JS page with no build step.

```sh
uv run -q --python 3.8 --with pytest pytest -q   # unit tests
sh tests/test_build.sh                           # package build check
sh tools/build_spk.sh 0.1.0-0001                 # build dist/*.spk
mkdir -p /tmp/sss-var && python3 tools/dev_server.py /tmp/sss-var   # preview at http://127.0.0.1:8765
```

## Licence

[MIT](LICENSE). Not affiliated with or endorsed by Synology Inc. "Synology",
"DSM", "Synology Drive" and "ShareSync" are trademarks of Synology Inc.
