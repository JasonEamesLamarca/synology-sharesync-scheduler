#!/bin/sh
# Build dist/ShareSyncScheduler-<version>.spk (uncompressed tar: INFO, package.tgz, conf/, scripts/, icons).
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="${1:-$(cat "$ROOT/VERSION")}"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/pkg/lib" "$STAGE/spk" "$ROOT/dist"
cp -R "$ROOT/package/bin" "$ROOT/package/ui" "$STAGE/pkg/"
cp -R "$ROOT/src/sss" "$STAGE/pkg/lib/"
find "$STAGE/pkg" -name '__pycache__' -prune -exec rm -rf {} +
sed -i "s/^__version__ = .*/__version__ = \"$VERSION\"/" "$STAGE/pkg/lib/sss/__init__.py"
# Set modes explicitly: the source tree may sit on a filesystem without Unix modes.
find "$STAGE/pkg" -type d -exec chmod 755 {} +
find "$STAGE/pkg" -type f -exec chmod 644 {} +
chmod 755 "$STAGE/pkg/bin/sss-daemon" "$STAGE/pkg/bin/sssd.py" "$STAGE/pkg/ui/index.cgi"
tar -czf "$STAGE/spk/package.tgz" --owner=0 --group=0 -C "$STAGE/pkg" .
sed "s/@VERSION@/$VERSION/" "$ROOT/package/INFO.in" > "$STAGE/spk/INFO"
cp -R "$ROOT/package/conf" "$ROOT/package/scripts" "$ROOT/package/PACKAGE_ICON.PNG" "$ROOT/package/PACKAGE_ICON_256.PNG" "$STAGE/spk/"
find "$STAGE/spk/conf" "$STAGE/spk/scripts" -type d -exec chmod 755 {} +
find "$STAGE/spk" -type f -exec chmod 644 {} +
for s in start-stop-status preinst postinst preuninst postuninst preupgrade postupgrade; do
  chmod 755 "$STAGE/spk/scripts/$s"
done
OUT="$ROOT/dist/ShareSyncScheduler-$VERSION.spk"
tar -cf "$OUT" --owner=0 --group=0 -C "$STAGE/spk" INFO package.tgz conf scripts PACKAGE_ICON.PNG PACKAGE_ICON_256.PNG
echo "$OUT"
