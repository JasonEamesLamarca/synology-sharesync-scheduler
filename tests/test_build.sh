#!/bin/sh
# Builds the .spk and checks its layout. Exit non-zero on any problem.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SPK="$(sh "$ROOT/tools/build_spk.sh" 0.0.0-test)"
T="$(mktemp -d)"; trap 'rm -rf "$T"; rm -f "$SPK"' EXIT
fail() { echo "FAIL: $*"; exit 1; }
tar -tf "$SPK" > "$T/list"
for f in INFO package.tgz conf/privilege scripts/start-stop-status scripts/postinst scripts/preuninst \
         scripts/postupgrade scripts/common.sh PACKAGE_ICON.PNG PACKAGE_ICON_256.PNG; do
  grep -qx "$f" "$T/list" || fail "missing $f in spk"
done
tar -xf "$SPK" -C "$T"
for k in package version os_min_ver description arch maintainer dsmuidir dsmappname; do
  grep -q "^$k=" "$T/INFO" || fail "INFO lacks $k"
done
grep -qx 'version="0.0.0-test"' "$T/INFO" || fail "version not substituted"
grep -q '"run-as":"package"' "$T/conf/privilege" || fail "privilege must be run-as package (root is refused, spike B)"
for s in start-stop-status preinst postinst preuninst postuninst preupgrade postupgrade; do
  [ -x "$T/scripts/$s" ] || fail "script $s not executable"
done
tar -tzf "$T/package.tgz" > "$T/pkglist"
for f in ./lib/sss/daemon.py ./lib/sss/webapp.py ./ui/index.cgi ./ui/config ./ui/app.js ./bin/sss-daemon ./bin/sssd.py ./ui/images/icon_256.png; do
  grep -qx "$f" "$T/pkglist" || fail "package.tgz lacks $f"
done
grep -q '__pycache__' "$T/pkglist" && fail "package.tgz contains __pycache__"
mkdir "$T/pkg"; tar -xzf "$T/package.tgz" -C "$T/pkg"
[ -x "$T/pkg/ui/index.cgi" ] && [ -x "$T/pkg/bin/sss-daemon" ] || fail "entry points not executable"
python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$T/pkg/ui/config" || fail "ui/config not JSON"
echo "build OK: $(basename "$SPK")"
