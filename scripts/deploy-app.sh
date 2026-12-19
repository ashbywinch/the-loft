#!/bin/bash
# Publish the static app to Cloudflare Pages (project the-loft).
#
# Usage: scripts/deploy-app.sh
# Requires CLOUDFLARE_API_TOKEN with Pages edit permission and a `wrangler`
# executable (set WRANGLER to override the one on PATH).
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo"

wrangler_bin="${WRANGLER:-wrangler}"
if ! command -v "$wrangler_bin" >/dev/null 2>&1; then
    echo "deploy-app: wrangler not found — install it or set WRANGLER" >&2
    exit 1
fi

rm -rf app/dist
make app-build

stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
cp -R app/styles.css app/dist app/vendor "$stage"/
boot_hash="$(sha256sum app/dist/boot.js | cut -c1-12)"
boot_name="boot-${boot_hash}.js"
mv "$stage/dist/boot.js" "$stage/dist/${boot_name}"
sed "s|\./dist/boot\.js|./dist/${boot_name}|g" app/index.html > "$stage/index.html"
cp app/_headers "$stage/_headers"

"$wrangler_bin" pages deploy "$stage" --project-name the-loft --branch main --commit-dirty=true
