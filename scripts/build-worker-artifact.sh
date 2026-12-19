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

wrangler_bin="${WRANGLER:-wrangler}"
if ! command -v "$wrangler_bin" >/dev/null 2>&1; then
    echo "build-worker: wrangler not found — install it or set WRANGLER" >&2
    exit 1
fi

rm -rf "$out"
cd "$repo/worker"
"$wrangler_bin" deploy --dry-run --outdir "$out"
if [ ! -f "$out/index.js" ]; then
    echo "build-worker: wrangler did not produce $out/index.js" >&2
    exit 1
fi
