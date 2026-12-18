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

DSM installs package files owned by the package's own unprivileged user, so root
must never run them in place. The boot-up task's script (stored by DSM, owned by
root) copies the service code into the root-owned folder
`/volume1/@ShareSyncScheduler-root` and starts it from there.

Control Panel → Task Scheduler → Create → Triggered Task → User-defined script

- General: Task = `ShareSync Scheduler service`, User = `root`, Event = `Boot-up`, Enabled
- Task Settings → Run command → User-defined script: paste the whole script below
  (it is also in the repository as `package/root/boot-task.sh`)

```sh
# ShareSync Scheduler — root boot-up task script (DSM Task Scheduler, user root).
# This text lives in DSM's own root-owned task list, NOT in the package: the
# package's files belong to the unprivileged package user, so root must never
# execute them in place. It copies the service code into a root-owned folder,
# then (re)starts the service from that copy. Run it again after each upgrade.
SRC=/var/packages/ShareSyncScheduler/target
DST=/volume1/@ShareSyncScheduler-root
LOG=/var/log/ShareSyncScheduler-boot.log
[ -f "$SRC/bin/sssd.py" ] || { echo "$(date) package not installed" >> "$LOG"; exit 0; }
rm -rf "$DST.new"
mkdir -m 700 "$DST.new" || exit 1
cp -RP "$SRC/bin" "$SRC/lib" "$DST.new/" || exit 1
find "$DST.new" ! -type f ! -type d -delete          # drop symlinks and special files
find "$DST.new" -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root "$DST.new" && chmod -R u=rwX,go=rX "$DST.new" && chmod 755 "$DST.new"
pkill -TERM -f "$DST/bin/sssd.py" && sleep 3
rm -rf "$DST" && mv "$DST.new" "$DST"
setsid /usr/bin/python3 -I "$DST/bin/sssd.py" </dev/null >>"$LOG" 2>&1 &
echo "$(date) started from $DST (pid $!)" >> "$LOG"
```

Click OK, then select the task and click **Run** to start the service now
(after a reboot it starts by itself). The status pill in the app changes from
"Service not running" to "Monitor only".

**After every upgrade**, select the task and click **Run** again: that copies
the new version into the root-owned folder and restarts the service. The app
shows a banner and a DSM notification until you do.

## 3. Configure

Open ShareSync Scheduler from the main menu, add devices and rules, and switch
on **Control ShareSync** under Settings when the event log shows the decisions
you expect.

## Stopping, upgrading, uninstalling

- **Stop** the package in Package Center: the service resumes the connections
  it paused (unless you switched that off) and idles.
- **Upgrade**: install the new `.spk` over the old one, then click **Run** on
  the task (see above). Settings are kept.
- **Uninstall**: the service resumes what it paused and exits. Then delete the
  Task Scheduler task and the folder `/volume1/@ShareSyncScheduler-root`.
- A **NAS shutdown or reboot** does not resume anything.
