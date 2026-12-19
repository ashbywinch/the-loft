#!/bin/bash
# Stage the static app for Cloudflare Pages: the shell, styles, vendor files
# and the built dist, with the boot asset content-hashed and index.html
# pointing at that exact file.
#
# Usage: scripts/stage-app.sh <empty-or-new-stage-dir>
set -euo pipefail

if [ "$#" -ne 1 ] || [ -z "${1:-}" ]; then
    echo "usage: scripts/stage-app.sh <stage-dir>" >&2
    exit 2
fi

repo="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo"

stage="$1"
if [ ! -f app/dist/boot.js ]; then
    echo "stage-app: app/dist/boot.js is missing — run make app-build first" >&2
    exit 1
fi

rm -rf "$stage"
mkdir -p "$stage"
cp -R app/styles.css app/dist app/vendor "$stage"/
boot_hash="$(sha256sum app/dist/boot.js | cut -c1-12)"
boot_name="boot-${boot_hash}.js"
mv "$stage/dist/boot.js" "$stage/dist/${boot_name}"
sed "s|\./dist/boot\.js|./dist/${boot_name}|g" app/index.html > "$stage/index.html"
cp app/_headers "$stage/_headers"
