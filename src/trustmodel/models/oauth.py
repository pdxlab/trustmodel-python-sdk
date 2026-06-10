"""
OAuth 2.1 data models for the TrustModel Connected Apps provider.

Response models for the OAuth endpoints served at the API root
(``/mcp/oauth/*``) by the aurora-gateway Connected Apps provider.

TRUS-1187
"""

from __future__ import annotations

from typing import Optional

from trustmodel.compat import BaseModel, Field


class TokenResponse(BaseModel):
    """A successful response from ``POST /mcp/oauth/token``.

    The ``refresh_token`` field is only present for the
    ``authorization_code`` and ``refresh_token`` grants — the
    ``client_credentials`` grant never returns one.
    """

    access_token: str = Field(..., description="The OAuth 2.1 bearer access token")
    token_type: str = Field(default="Bearer", description="Token type (always 'Bearer')")
    expires_in: int = Field(..., description="Access-token lifetime in seconds")
    scope: Optional[str] = Field(default=None, description="Space-separated list of granted scopes")
    refresh_token: Optional[str] = Field(
        default=None,
        description="Refresh token (authorization_code / refresh_token grants only)",
    )

    @property
    def scopes(self) -> list:
        """Granted scopes split into a list (empty if no scope was returned)."""
        return self.scope.split() if self.scope else []


__all__ = ["TokenResponse"]
