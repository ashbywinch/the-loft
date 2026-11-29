"""EventColumns."""

from __future__ import annotations


class EventColumns:
    """The one frozen column list the event hash is taken over."""

    COLUMNS: tuple[str, ...] = (
        "event_id",
        "change_id",
        "entity_kind",
        "entity_id",
        "event_no",
        "entity_version",
        "event_type",
        "payload",
        "payload_schema",
        "recorded_at",
        "actor_kind",
        "actor_id",
        "command_id",
        "app_version",
        "prev_hash",
    )
