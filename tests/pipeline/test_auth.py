"""The identity seam: the Google session cookie round-trips,
the archive's email mapping resolves the narrator, and the login endpoint
fails honestly when the OAuth client isn't configured."""

from __future__ import annotations

import pytest

from loft.app.api import auth
from loft.app.api.grant_answer import GrantAnswer
from loft.app.api.minted_session import MintedSession
from loft.app.api.session_store import SessionStore
from loft.app.api.session_user import SessionUser
from loft.archive.archive import Archive
from loft.live.file_store import MemoryStore
from loft.records.records import validate_identity


@pytest.fixture(autouse=True)
def secret(monkeypatch: pytest.MonkeyPatch) -> None:
    # lucidlint: ignore monkeypatch the session-secret config seam — every auth path needs a signing key
    monkeypatch.setenv("THE_LOFT_SESSION_SECRET", "test-secret")


def _expire_the_grace(state: str) -> None:
    """Age the state's minted session past the grace window — the retry that
    would have landed the cookie came too late."""
    auth._auth_state.recent_sessions[state].minted_at -= MintedSession.GRACE_SECONDS + 1


def test_session_cookie_round_trips() -> None:
    cookie = auth.session_cookie(SessionUser("alex@example.com", "Alex Hale", "pic"))
    session = auth.session_user_from_cookie(f"session={cookie}; other=1")
    assert session == SessionUser("alex@example.com", "Alex Hale", "pic")


def test_session_identity_casefolds_the_email() -> None:
    """The archive matches people by casefolded email — the identity carries
    it folded, so no minting path has to remember to."""
    assert SessionUser("Alex.Hale@Example.com", "Alex").email == "alex.hale@example.com"


def test_session_cookie_rejects_tampering() -> None:
    cookie = auth.session_cookie(SessionUser("alex@example.com", "Alex Hale", ""))
    tampered = cookie[:-4] + ("AAAA" if cookie[-4:] != "AAAA" else "BBBB")
    assert auth.session_user_from_cookie(tampered) is None
    assert auth.session_user_from_cookie(None) is None


def test_a_session_is_revocable_and_expires() -> None:
    now = [1000.0]
    sessions = SessionStore(ttl_seconds=60, clock=lambda: now[0])
    user = SessionUser("alex@example.com", "Alex Hale", "")
    session_id = sessions.start(user)
    assert sessions.user(session_id) == user

    assert sessions.revoke(session_id) is True
    assert sessions.user(session_id) is None
    assert sessions.revoke(session_id) is False

    expiring = sessions.start(user)
    now[0] += 61
    assert sessions.user(expiring) is None


def test_a_cookie_names_a_session_the_service_can_revoke() -> None:
    user = SessionUser("revoke@example.com", "Revoke", "")
    cookie = auth.session_cookie(user)
    assert auth.session_user_from_cookie(cookie) == user
    assert auth.revoke_cookie(cookie) is True
    assert auth.session_user_from_cookie(cookie) is None


def test_a_session_binds_a_csrf_token_the_cookie_echoes() -> None:
    cookie = auth.session_cookie(SessionUser("csrf@example.com", "Csrf", ""))
    token = auth.csrf_token_from_cookie(cookie)
    assert token is not None and len(token) > 20
    assert auth.csrf_matches(cookie, token) is True
    assert auth.csrf_matches(cookie, "wrong") is False
    assert auth.csrf_matches(cookie, None) is False
    assert auth.csrf_cookie_options().httponly is False


def test_the_session_cookie_is_httponly_secure_and_strict() -> None:
    options = auth.cookie_options()
    assert options.httponly is True
    assert options.secure is True
    assert options.samesite == "strict"
    assert options.max_age == int(auth.SESSION_MAX_AGE.total_seconds())


def test_person_for_email_maps_from_the_archive() -> None:
    archive = Archive(MemoryStore())
    archive.save_identity(
        "people",
        validate_identity(
            "people",
            {"people": [{"id": "p-alex", "name": "Alex Hale", "email": "Alex.Hale@Example.com"}], "relationships": []},
        ),
    )
    assert auth.person_for_email(archive, "alex.hale@example.com") == "p-alex"
    assert auth.person_for_email(archive, "nobody@example.com") is None
    assert auth.person_for_email(archive, None) is None


def test_login_fails_honestly_without_a_client(monkeypatch: pytest.MonkeyPatch) -> None:
    # lucidlint: ignore monkeypatch the test's subject is the env seam — missing config must fail honestly
    monkeypatch.delenv("THE_LOFT_GOOGLE_WEB_CLIENT_ID", raising=False)
    # lucidlint: ignore monkeypatch same env seam — the pair must both be absent
    monkeypatch.delenv("THE_LOFT_GOOGLE_WEB_CLIENT_SECRET", raising=False)
    result = auth.login_url()
    assert result.status == "error"
    assert "not configured" in result.detail


def test_login_asks_for_the_account_chooser(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate's "sign in as someone else" must be able to pick a different
    Google account: the flow always asks for the chooser. Without it Google
    silently re-enters with the remembered account, so the button would lie."""
    # lucidlint: ignore monkeypatch the test's subject is the env seam — the client config builds the flow
    monkeypatch.setenv("THE_LOFT_GOOGLE_WEB_CLIENT_ID", "client")
    # lucidlint: ignore monkeypatch same env seam — the pair configures the client
    monkeypatch.setenv("THE_LOFT_GOOGLE_WEB_CLIENT_SECRET", "secret")
    result = auth.login_url()
    assert result.status == "ok"
    assert "prompt=select_account" in result.auth_url


def test_me_payload_uses_the_archive_person(monkeypatch: pytest.MonkeyPatch) -> None:
    # lucidlint: ignore monkeypatch the test's subject is the env seam — the client config drives the flow
    monkeypatch.setenv("THE_LOFT_GOOGLE_WEB_CLIENT_ID", "client")
    # lucidlint: ignore monkeypatch same env seam — the pair configures the client
    monkeypatch.setenv("THE_LOFT_GOOGLE_WEB_CLIENT_SECRET", "secret")
    archive = Archive(MemoryStore())
    archive.save_identity(
        "people",
        validate_identity(
            "people",
            {"people": [{"id": "p-alex", "name": "Alex Hale", "email": "alex@example.com"}], "relationships": []},
        ),
    )
    cookie = f"{auth.GoogleOAuth.COOKIE_NAME}={auth.session_cookie(SessionUser('alex@example.com', 'A', ''))}"
    session = auth.session_user_from_cookie(cookie)
    assert session is not None
    answer = auth.me_payload(archive, session)
    assert answer.authenticated
    assert answer.to_dict()["person"] == "p-alex"
    assert auth.me_payload(archive, None).to_dict() == {"authenticated": False}


def test_device_grant_unconfigured_fails_honestly(monkeypatch: pytest.MonkeyPatch) -> None:
    # lucidlint: ignore monkeypatch the test's subject is the env seam — missing device config must fail honestly
    monkeypatch.delenv("THE_LOFT_GOOGLE_DEVICE_CLIENT_ID", raising=False)
    result = auth.start_device_grant()
    assert result.status == "error"
    assert "not configured" in result.detail
    assert auth.poll_device_grant("no-such-state").status == "error"


def test_device_grant_round_trip_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the device client configured, start records a grant and poll
    reports pending until Google approves (the token endpoint is Google's —
    a real approval is an end-to-end manual step; the state machinery and
    the id_token binding are what the server owns)."""
    # lucidlint: ignore monkeypatch the device client config is the env seam the flow reads
    monkeypatch.setenv("THE_LOFT_GOOGLE_DEVICE_CLIENT_ID", "device-client")
    # lucidlint: ignore monkeypatch same env seam — the pair configures the device client
    monkeypatch.setenv("THE_LOFT_GOOGLE_DEVICE_CLIENT_SECRET", "device-secret")

    def _pending_post(url: str, data: dict[str, str]) -> GrantAnswer:
        # the scripted Google seam: start succeeds, the token poll pends
        if "device/code" in url:
            return GrantAnswer.from_dict({"device_code": "dc-1", "user_code": "ABCD-EFGH", "interval": "5"})
        return GrantAnswer.from_dict({"error": "authorization_pending"})

    def _fake_verify(token: str) -> SessionUser | None:
        if token != "jwt":
            return None
        return SessionUser("alex.hale@example.com")

    started = auth.start_device_grant(_post=_pending_post)
    assert started.status == "ok"
    assert started.user_code == "ABCD-EFGH"
    pending = auth.poll_device_grant(started.state, _post=_pending_post)
    assert pending.status == "pending"
    # the grant is consumed after a successful token exchange
    ok = auth.poll_device_grant(
        started.state,
        _post=lambda url, data: GrantAnswer.from_dict({"id_token": "jwt"}),
        _verify=_fake_verify,
    )
    assert ok.status == "ok"
    assert ok.user is not None
    assert ok.user.email == "alex.hale@example.com"
    # the grace window: a lost poll response (the phone's network) must be
    # able to re-issue the minted session — then it expires
    again = auth.poll_device_grant(
        started.state,
        _post=lambda url, data: GrantAnswer.from_dict({"id_token": "jwt"}),
        _verify=_fake_verify,
    )
    assert again.status == "ok"
    assert again.user is not None
    assert again.user.email == "alex.hale@example.com"
    _expire_the_grace(started.state)
    assert auth.poll_device_grant(started.state).status == "error"  # grace expired


def test_minted_session_grace_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """The complete endpoint's source: the minted session, while the grace
    holds — then gone."""
    # lucidlint: ignore monkeypatch the device client config is the env seam the flow reads
    monkeypatch.setenv("THE_LOFT_GOOGLE_DEVICE_CLIENT_ID", "device-client")
    # lucidlint: ignore monkeypatch same env seam — the pair configures the device client
    monkeypatch.setenv("THE_LOFT_GOOGLE_DEVICE_CLIENT_SECRET", "device-secret")

    def _fake_post(url: str, data: dict[str, str]) -> GrantAnswer:
        if "device/code" in url:
            return GrantAnswer.from_dict({"device_code": "dc-1", "user_code": "ABCD-EFGH", "interval": "5"})
        return GrantAnswer.from_dict({"id_token": "jwt"})

    def _fake_verify(token: str) -> SessionUser | None:
        return SessionUser("alex.hale@example.com") if token == "jwt" else None

    started = auth.start_device_grant(_post=_fake_post)
    ok = auth.poll_device_grant(started.state, _post=_fake_post, _verify=_fake_verify)
    assert ok.status == "ok"
    minted = auth.minted_session(started.state)
    assert minted is not None
    assert minted.email == "alex.hale@example.com"
    _expire_the_grace(started.state)
    assert auth.minted_session(started.state) is None
    assert auth.minted_session("no-such-state") is None
