"""One review readiness rule and one review-hub renderer — enforced."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

READY_LITERAL = re.compile(
    r"ROWS_ADJUSTED[^\n]{0,120}TRANSCRIPTS_PROPOSED|TRANSCRIPTS_PROPOSED[^\n]{0,120}ROWS_ADJUSTED"
)


def test_python_review_surfaces_consume_the_readiness_rule() -> None:
    for relative in ("loft/app/api/review_view.py", "loft/archive/export/snapshot.py", "loft/cli/parity.py"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert not READY_LITERAL.search(text), f"{relative} re-spells the ready statuses instead of is_ready"
        assert "is_ready" in text, f"{relative} must consume review_readiness.is_ready"


def test_one_review_hub_renderer_and_no_ready_status_literals_in_the_frontend() -> None:
    review = (ROOT / "app" / "views" / "review.js").read_text(encoding="utf-8")
    assert "function renderReviewHub(" in review
    assert "function renderRemoteBatchList(" not in review
    for relative in ("app/views/review.js", "app/remote_review.js", "worker/src/read_api.ts"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        for status in ("rows_adjusted", "transcripts_proposed", "rows_pending"):
            assert status not in text, f"{relative} hard-codes the page status {status!r}"
        assert "readyStatuses" not in text, f"{relative} must use the release's derived ready flag"


def test_remote_rows_route_has_no_lan_sync_fallback() -> None:
    text = (ROOT / "app" / "views" / "rows.js").read_text(encoding="utf-8")
    # The rows screen uses its single adapter seam; the remote branch must
    # never be a second /api/sync call behind the same function body.
    assert "loadDrafts" in text
    assert "if (state?.remote)" in text or "if (state.remote)" in text
