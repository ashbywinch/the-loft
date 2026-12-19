#!/bin/bash
# Deploy the prebuilt Worker artifact to Cloudflare Workers.
#
# Usage: scripts/deploy-worker.sh
# Normal deployment is CI-only: the protected deploy-remote workflow verifies
# the tested commit, downloads the CI-built Worker bundle and calls this
# script. Local use is refused unless the owner sets
# LOFT_BREAK_GLASS_DEPLOY=1 and supplies CLOUDFLARE_API_TOKEN manually.
# The pinned Wrangler CLI is provisioned by `make install-wrangler`.
set -euo pipefail

if [ "${GITHUB_ACTIONS:-}" != "true" ]; then
    if [ "${LOFT_BREAK_GLASS_DEPLOY:-}" != "1" ]; then
        echo "deploy-worker: local deployment is disabled — use the protected deploy-remote workflow" >&2
        echo "deploy-worker: owner break-glass: LOFT_BREAK_GLASS_DEPLOY=1 with a manually supplied CLOUDFLARE_API_TOKEN" >&2
        exit 1
    fi
    if [ -z "${CLOUDFLARE_API_TOKEN:-}" ]; then
        echo "deploy-worker: break-glass requires a manually supplied CLOUDFLARE_API_TOKEN" >&2
        exit 1
    fi
    echo "deploy-worker: BREAK-GLASS deployment by ${USER:-unknown} from $(pwd)" >&2
fi

repo="$(cd "$(dirname "$0")/.." && pwd)"
bundle="${LOFT_WORKER_BUNDLE:-$repo/worker-bundle/index.js}"
if [ ! -f "$bundle" ]; then
    echo "deploy-worker: prebuilt bundle $bundle is missing" >&2
    exit 1
fi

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
    echo "deploy-worker: wrangler not found — run make install-wrangler" >&2
    exit 1
fi

cd "$repo/worker"
"$wrangler_bin" deploy "$bundle" --config wrangler.toml --no-bundle
