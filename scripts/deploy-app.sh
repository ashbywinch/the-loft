#!/bin/bash
# Publish the static app to Cloudflare Pages (project the-loft).
#
# Usage: scripts/deploy-app.sh
# Requires CLOUDFLARE_API_TOKEN with Pages edit permission and a `wrangler`
# executable provisioned by `make install-wrangler` (set WRANGLER to override).
#
# Normal deployment is CI-only: the protected deploy-remote workflow builds
# once and passes its staged directory in LOFT_STAGE_DIR. A local invocation
# is refused unless the owner explicitly sets LOFT_BREAK_GLASS_DEPLOY=1 and
# supplies the deployment token in the environment (break-glass for a CI
# outage; never stored in the repo or .env).
set -euo pipefail

if [ "${GITHUB_ACTIONS:-}" != "true" ]; then
    if [ "${LOFT_BREAK_GLASS_DEPLOY:-}" != "1" ]; then
        echo "deploy-app: local deployment is disabled — use the protected deploy-remote workflow" >&2
        echo "deploy-app: owner break-glass: LOFT_BREAK_GLASS_DEPLOY=1 with a manually supplied CLOUDFLARE_API_TOKEN" >&2
        exit 1
    fi
    if [ -z "${CLOUDFLARE_API_TOKEN:-}" ]; then
        echo "deploy-app: break-glass requires a manually supplied CLOUDFLARE_API_TOKEN" >&2
        exit 1
    fi
    echo "deploy-app: BREAK-GLASS deployment by ${USER:-unknown} from $(pwd)" >&2
fi

repo="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo"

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
    echo "deploy-app: wrangler not found — run make install-wrangler" >&2
    exit 1
fi

stage="${LOFT_STAGE_DIR:-}"
cleanup=0
if [ -n "$stage" ]; then
    if [ ! -f "$stage/index.html" ] || [ ! -d "$stage/dist" ]; then
        echo "deploy-app: LOFT_STAGE_DIR '$stage' is not a staged app" >&2
        exit 1
    fi
else
    stage="$(mktemp -d)"
    cleanup=1
    make app-build
    scripts/stage-app.sh "$stage"
fi
trap '[ "$cleanup" = 0 ] || rm -rf "$stage"' EXIT

"$wrangler_bin" pages deploy "$stage" --project-name the-loft --branch main --commit-dirty=true
