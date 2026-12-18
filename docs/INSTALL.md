# Installing ShareSync Scheduler

Tested on DSM 7.1.1-42962 (NAS-A) with Synology Drive Server 3.2.2.

## Why there are two steps

DSM 7 refuses to run manually installed packages as root (Package Center error
319, "invalid package privilege content"). Pinging devices and pausing ShareSync
both need root. So the package provides the page and settings, and a small
background service is started as root by a DSM Task Scheduler boot-up task. The
service may only list, pause and resume ShareSync connections, ping the devices
you configure, and (only if you choose that mode) stop/start Synology Drive
Server.

## 1. Install the package

Package Center → Manual Install → choose `ShareSyncScheduler-<version>.spk` →
accept the third-party warning → Done. "ShareSync Scheduler" appears in the DSM
main menu. It starts in **monitor-only** mode: it logs what it would do and
changes nothing.

## 2. Add the boot-up task (once)

Control Panel → Task Scheduler → Create → Triggered Task → User-defined script

- General: Task = `ShareSync Scheduler service`, User = `root`, Event = `Boot-up`, Enabled
- Task Settings → Run command → User-defined script:

  ```
  sh /var/packages/ShareSyncScheduler/target/bin/sss-daemon
  ```

Click OK, then select the task and click **Run** to start the service now
(after a reboot it starts by itself). The status pill in the app changes from
"Service not running" to "Monitor only".

## 3. Configure

Open ShareSync Scheduler from the main menu, add devices and rules, and switch
on **Control ShareSync** under Settings when the event log shows the decisions
you expect.

## Stopping, upgrading, uninstalling

- **Stop** the package in Package Center: the service resumes the connections
  it paused (unless you switched that off) and idles.
- **Upgrade**: install the new `.spk` over the old one; the service reloads
  itself and keeps your settings.
- **Uninstall**: the service resumes what it paused and exits. Then delete the
  Task Scheduler task.
- A **NAS shutdown or reboot** does not resume anything.
