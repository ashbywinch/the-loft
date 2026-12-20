"""The Python side of the shared TS engine bridge.

The review and identification engine lives once in ``worker/src``. The Worker
runs it directly; the laptop service runs the same modules through this small
persistent Node bridge, so there is no second Python copy to keep in parity.
The bridge supplies the Python model transport as a callback for the engine's
chat calls.
"""

from __future__ import annotations

import atexit
import contextlib
import dataclasses
import json
import select
import subprocess
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any


class EngineBridgeError(RuntimeError):
    """A failed shared-engine operation, carrying the engine's error kind."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind: str = kind
        self.message: str = message


@dataclasses.dataclass(frozen=True)
class EngineRequest:
    """One bridge request: the operation, its input and transport mode."""

    op: str
    input: Any
    transport: str


@dataclasses.dataclass(frozen=True)
class BridgeEvent:
    """One line from the TS engine: a model call, its result or its error."""

    kind: str
    system: str = ""
    user: str = ""
    with_options: bool = False
    reasoning: bool = False
    result: Any = None
    error_kind: str = "bridge"
    message: str = ""

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> BridgeEvent:
        return cls(
            kind=str(raw.get("type") or ""),
            system=str(raw.get("system") or ""),
            user=str(raw.get("user") or ""),
            with_options=bool(raw.get("with_options")),
            reasoning=bool(raw.get("reasoning")),
            result=raw.get("result"),
            error_kind=str(raw.get("kind") or "bridge"),
            message=str(raw.get("message") or ""),
        )


@dataclasses.dataclass(frozen=True)
class ModelReply:
    """A model-transport answer sent back to the engine."""

    type: str = "reply"
    content: str = ""
    reasoning: str | None = ""


@dataclasses.dataclass(frozen=True)
class ModelFailure:
    """A model-transport failure sent back to the engine."""

    type: str = "error"
    message: str = ""


@dataclasses.dataclass
class BridgeSession:
    """One live Node bridge process and its stderr drain thread."""

    bridge: Path
    node: str
    process: subprocess.Popen[str]
    stderr_chunks: list[str]
    drain: threading.Thread


def _close_bridge(session: BridgeSession, *, kill: bool = False, timeout: float = 1.0) -> str:
    process = session.process
    if kill and process.poll() is None:
        with contextlib.suppress(OSError):
            process.kill()
    with contextlib.suppress(OSError):
        if process.stdin is not None:
            process.stdin.close()
    note = ""
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if process.poll() is None:
            process.kill()
        process.wait()
        note = "the shared engine did not exit after its input closed"
    session.drain.join(timeout=1)
    return " ".join(part for part in (note, "".join(session.stderr_chunks).strip()) if part)[:400]


class _BridgeSlot:
    """One thread's bridge session, closed when the thread-local slot is cleared."""

    def __init__(self) -> None:
        self.session: BridgeSession | None = None

    def __del__(self) -> None:
        session = self.session
        self.session = None
        if session is not None:
            _close_bridge(session)


class SharedEngine:
    """Run operations on the bundled TS engine, proxying model calls."""

    BRIDGE: Path = Path(__file__).resolve().parents[2] / "worker" / "dist" / "engine_bridge.js"
    NODE: str = "node"
    READ_TIMEOUT_SECONDS: float = 30.0
    CLOSE_TIMEOUT_SECONDS: float = 1.0
    _local = threading.local()

    @classmethod
    def _slot(cls) -> _BridgeSlot:
        slot = getattr(cls._local, "slot", None)
        if slot is None:
            slot = _BridgeSlot()
            cls._local.slot = slot
        return slot

    @classmethod
    def wire(cls, value: Any) -> Any:
        """Convert Python records to the JSON values the bridge expects."""
        if isinstance(value, Mapping):
            return {str(key): cls.wire(entry) for key, entry in value.items()}
        if isinstance(value, (list, tuple)):
            return [cls.wire(entry) for entry in value]
        if hasattr(value, "to_dict") and callable(value.to_dict):
            return cls.wire(value.to_dict())
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return {field.name: cls.wire(getattr(value, field.name)) for field in dataclasses.fields(value)}
        return value

    @classmethod
    def _close_session(cls, session: BridgeSession, *, kill: bool = False) -> str:
        slot = getattr(cls._local, "slot", None)
        if slot is not None and slot.session is session:
            slot.session = None
        return _close_bridge(session, kill=kill, timeout=cls.CLOSE_TIMEOUT_SECONDS)

    @classmethod
    def close(cls) -> None:
        """Close this thread's bridge process."""
        slot = getattr(cls._local, "slot", None)
        if slot is not None and slot.session is not None:
            cls._close_session(slot.session)

    @classmethod
    def _session(cls) -> BridgeSession:
        slot = cls._slot()
        current = slot.session
        if current is not None:
            if current.bridge == cls.BRIDGE and current.node == cls.NODE and current.process.poll() is None:
                return current
            cls._close_session(current)
        if not cls.BRIDGE.is_file():
            raise EngineBridgeError(
                "bridge",
                f"the shared engine bundle is missing at {cls.BRIDGE} — run `make app-build`",
            )
        try:
            process = subprocess.Popen(
                [cls.NODE, str(cls.BRIDGE)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except OSError as exc:
            raise EngineBridgeError("bridge", f"could not start the shared engine: {exc}") from exc
        assert process.stdin is not None and process.stdout is not None
        stderr_chunks: list[str] = []

        def drain_stderr() -> None:
            if process.stderr is not None:
                stderr_chunks.append(process.stderr.read())

        drain = threading.Thread(target=drain_stderr, daemon=True)
        drain.start()
        session = BridgeSession(cls.BRIDGE, cls.NODE, process, stderr_chunks, drain)
        cls._slot().session = session
        return session

    @classmethod
    def run(cls, operation: str, payload: Any = None, *, client: Any | None = None) -> Any:
        """Execute one engine operation and return its JSON result."""
        session = cls._session()
        process = session.process
        assert process.stdin is not None and process.stdout is not None
        request = EngineRequest(
            op=operation,
            input=cls.wire(payload),
            transport="callback" if client is not None else "none",
        )
        try:
            process.stdin.write(json.dumps(cls.wire(request), ensure_ascii=False, default=str) + "\n")
            process.stdin.flush()
        except OSError as exc:
            cls._close_session(session, kill=True)
            raise EngineBridgeError("bridge", f"the shared engine could not be reached: {exc}") from exc
        while True:
            ready, _, _ = select.select([process.stdout], [], [], cls.READ_TIMEOUT_SECONDS)
            if not ready:
                cls._close_session(session, kill=True)
                raise EngineBridgeError(
                    "bridge",
                    f"the shared engine did not answer within {cls.READ_TIMEOUT_SECONDS:g}s",
                )
            raw = process.stdout.readline()
            if not raw:
                stderr = cls._close_session(session)
                raise EngineBridgeError(
                    "bridge",
                    "the shared engine exited without a result" + (f": {stderr}" if stderr else ""),
                )
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                cls._close_session(session, kill=True)
                raise EngineBridgeError("bridge", f"the shared engine sent invalid JSON: {exc}") from exc
            if not isinstance(parsed, Mapping):
                cls._close_session(session, kill=True)
                raise EngineBridgeError("bridge", "the shared engine sent a non-object message")
            event = BridgeEvent.from_mapping(parsed)
            if event.kind == "chat":
                reply = cls._model_reply(client, event)
                with contextlib.suppress(OSError):
                    process.stdin.write(json.dumps(cls.wire(reply), ensure_ascii=False) + "\n")
                    process.stdin.flush()
                continue
            if event.kind == "result":
                return event.result
            if event.kind == "error":
                raise EngineBridgeError(event.error_kind, event.message)
            cls._close_session(session, kill=True)
            raise EngineBridgeError("bridge", f"the shared engine sent an unknown message: {event.kind!r}")

    @staticmethod
    def _model_reply(client: Any, event: BridgeEvent) -> ModelReply | ModelFailure:
        try:
            if event.with_options:
                content = client.chat(event.system, event.user, reasoning=event.reasoning)
            else:
                content = client.chat(event.system, event.user)
        except Exception as exc:  # the engine turns this into its own loud failure
            return ModelFailure(message=str(exc))
        reasoning = getattr(client, "last_reasoning", None)
        return ModelReply(content=str(content), reasoning=None if reasoning is None else str(reasoning))


atexit.register(SharedEngine.close)
