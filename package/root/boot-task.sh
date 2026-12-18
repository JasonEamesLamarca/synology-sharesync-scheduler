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
