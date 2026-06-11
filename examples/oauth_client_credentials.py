"""
OAuth 2.1 examples for the TrustModel Python SDK (TRUS-1187).

Demonstrates both supported flows against the TrustModel Connected Apps
provider:

* Client-credentials — server-to-server / machine clients.
* Authorization Code + PKCE — interactive apps that drive a browser.

EPIC TRUS-1183 (Connected Apps).
"""

import os

from trustmodel import TrustModelClient
from trustmodel.oauth import OAuthClientCredentials, PKCEAuthorizationCode, Scopes

BASE_URL = os.getenv("TRUSTMODEL_BASE_URL", "https://api.trustmodel.ai")


def client_credentials_example() -> None:
    """Authenticate a machine client with the client-credentials grant."""
    client = TrustModelClient.from_oauth_client_credentials(
        client_id=os.getenv("TRUSTMODEL_CLIENT_ID", "your-client-id"),
        client_secret=os.getenv("TRUSTMODEL_CLIENT_SECRET", "your-client-secret"),
        base_url=BASE_URL,
        scopes=[Scopes.TRUSTSCORE_READ, Scopes.EVALUATE_RUN],
    )
    # The token is fetched on the first API call and cached/refreshed for you.
    print("✅ OAuth client-credentials client ready")

    # Equivalent, passing an auth provider explicitly:
    auth = OAuthClientCredentials(
        client_id=os.getenv("TRUSTMODEL_CLIENT_ID", "your-client-id"),
        client_secret=os.getenv("TRUSTMODEL_CLIENT_SECRET", "your-client-secret"),
        base_url=BASE_URL,
        scopes=[Scopes.TRUSTSCORE_READ],
    )
    client = TrustModelClient(auth=auth)  # noqa: F841


def pkce_authorization_code_example() -> None:
    """Drive the interactive Authorization Code + PKCE (S256) flow."""
    flow = PKCEAuthorizationCode(
        client_id=os.getenv("TRUSTMODEL_PUBLIC_CLIENT_ID", "your-public-client-id"),
        base_url=BASE_URL,
        redirect_uri="https://yourapp.example.com/callback",
    )

    # 1. Build the authorization URL and send the user's browser there.
    authz = flow.create_authorization_url(scopes=[Scopes.TRUSTSCORE_READ, Scopes.REPORTS_READ])
    print("Open this URL in a browser:")
    print(authz["authorization_url"])
    # Persist authz["code_verifier"] and authz["state"] until the redirect returns.

    # 2. After the redirect, exchange the ?code=... for tokens.
    code = input("Paste the 'code' query param from the redirect: ").strip()
    token = flow.exchange_code(code=code, code_verifier=authz["code_verifier"])
    print(f"✅ Access token acquired (expires_in={token.expires_in}s)")

    # 3. Later, refresh the access token. The refresh token is rotated.
    if token.refresh_token:
        token = flow.refresh(refresh_token=token.refresh_token)
        print("🔄 Token refreshed")


if __name__ == "__main__":
    client_credentials_example()
    # pkce_authorization_code_example()  # uncomment to run the interactive flow
