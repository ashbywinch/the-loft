"""The store surface the identity service and its exporter need.

`LiveStore` implements it — over a file database or an in-memory one — so the
service is typed against the contract rather than a concrete store
(TECHSPEC/08 §19.7). The members are `Any` on purpose: each repository's
concrete type is the one the store exposes, and the contract suite pins the
behaviour in both database modes."""

from __future__ import annotations

from loft.live.protocols.batch_store import BatchStore
from loft.live.protocols.identity_store import IdentityStore
from loft.live.protocols.item_store import ItemStore
from loft.live.protocols.job_surface import JobSurface
from loft.live.protocols.page_store import PageStore
from loft.live.protocols.stage_store import StageSurface

__all__ = ["BatchStore", "IdentityStore", "ItemStore", "JobSurface", "PageStore", "StageSurface"]
