#!/bin/bash
# Build the remote Worker bundle once for deployment. The deploy job only
# uploads this artifact with `wrangler deploy --no-bundle`.
#
# Usage: scripts/build-worker-artifact.sh <outdir>
set -euo pipefail

if [ "$#" -ne 1 ] || [ -z "${1:-}" ]; then
    echo "usage: scripts/build-worker-artifact.sh <outdir>" >&2
    exit 2
fi

repo="$(cd "$(dirname "$0")/.." && pwd)"
out="$1"
case "$out" in
    /*) ;;
    *) out="$repo/$out" ;;
esac

local_wrangler="$repo/.tools/wrangler/node_modules/.bin/wrangler"
wrangler_bin="${WRANGLER:-}"
if [ -z "$wrangler_bin" ]; then
    if [ -x "$local_wrangler" ]; then
        wrangler_bin="$local_wrangler"
    else
        wrangler_bin="wrangler"
    fi
fi
if ! command -v "$wrangler_bin" >/dev/null 2>&1; then
    echo "build-worker: wrangler not found — run make install-wrangler" >&2
    exit 1
fi

rm -rf "$out"
cd "$repo/worker"
"$wrangler_bin" deploy --dry-run --outdir "$out"
if [ ! -f "$out/index.js" ]; then
    echo "build-worker: wrangler did not produce $out/index.js" >&2
    exit 1
fi
