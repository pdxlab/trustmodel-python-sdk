"""
OAuth 2.1 client support for the TrustModel SDK.

Public surface for the TrustModel Connected Apps OAuth flows
(EPIC TRUS-1183). Import auth providers, PKCE helpers, and the scope
taxonomy from here:

    from trustmodel.oauth import (
        OAuthClientCredentials,
        PKCEAuthorizationCode,
        Scopes,
    )

TRUS-1187
"""

from .auth import (
    OAuthClientCredentials,
    PKCEAuthorizationCode,
    PKCEChallenge,
    generate_pkce_pair,
)
from .scopes import Scopes

__all__ = [
    "OAuthClientCredentials",
    "PKCEAuthorizationCode",
    "PKCEChallenge",
    "generate_pkce_pair",
    "Scopes",
]
