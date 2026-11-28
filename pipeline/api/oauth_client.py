"""The Google web OAuth client this app runs as.

The record ``google_auth_oauthlib``'s Flow reads: which client the browser
signs in as, that client's secret, and the callback Google redirects to — plus
Google's two fixed endpoints. The wire shape (``{"web": {...}}``) is this
class's dict; no caller assembles it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class OAuthClient:
    """The web client the authorization-code flow runs as."""

    _AUTH_URI = "https://accounts.google.com/o/oauth2/auth"

    _TOKEN_URI = "https://oauth2.googleapis.com/token"

    client_id: str
    client_secret: str
    redirect_uri: str

    def to_dict(self) -> dict[str, Any]:
        """The client config ``Flow.from_client_config`` reads."""
        return {
            # lucidlint: ignore record-shape the wire record (client_id, client_secret, auth_uri, token_uri, redire
            "web": {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "auth_uri": OAuthClient._AUTH_URI,
                "token_uri": OAuthClient._TOKEN_URI,
                "redirect_uris": [self.redirect_uri],
            }
        }
