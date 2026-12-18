#!/usr/bin/env bash
# Run the B7-ii read flip on this checkout (docs/PLAN/rewrite-flip-runbook.md).
#
# Stop `loft serve` and `loft work` first. The script rebuilds the live
# projections, proves parity, writes and verifies a backup, sets
# LOFT_READ_DB=1 in .env, publishes from the database, and freezes the
# old-shape archive tree read-only. Restart the server and worker and walk the
# app afterwards. Arguments are passed to `loft cutover`.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
exec "$repo/scripts/loft" cutover "$@"
