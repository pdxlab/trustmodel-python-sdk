"""
Tests for OAuth 2.1 client support (TRUS-1187).

All HTTP calls to the token endpoint are mocked at
``trustmodel.oauth.auth.requests.post``. No network is touched.
"""

import base64
import hashlib
from unittest.mock import Mock, patch

import pytest

import trustmodel
from trustmodel.exceptions import AuthenticationError, TrustModelError, ValidationError
from trustmodel.models.oauth import TokenResponse
from trustmodel.oauth import (
    OAuthClientCredentials,
    PKCEAuthorizationCode,
    PKCEChallenge,
    Scopes,
    generate_pkce_pair,
)

BASE_URL = "https://api.trustmodel.ai"


def _token_resp(status_code=200, json_data=None):
    """Build a mock ``requests`` response for the token endpoint."""
    resp = Mock()
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    resp.text = ""
    return resp


# --------------------------------------------------------------------------- #
# Scopes
# --------------------------------------------------------------------------- #


class TestScopes:
    def test_scope_constants(self):
        assert Scopes.TRUSTSCORE_READ == "trustscore:read"
        assert Scopes.REPORTS_READ == "reports:read"
        assert Scopes.EVALUATE_RUN == "evaluate:run"
        assert Scopes.SCORE_READ == "score:read"
        assert Scopes.REDTEAM_RUN == "redteam:run"
        assert Scopes.TELEMETRY_WRITE == "telemetry:write"
        assert Scopes.TELEMETRY_READ == "telemetry:read"
        assert Scopes.DATASCAN_RUN == "datascan:run"
        assert Scopes.GOVERN_ENFORCE == "govern:enforce"
        assert Scopes.AGENT_READ == "agent:read"
        assert Scopes.EDGE_ENROLL == "edge:enroll"

    def test_groupings(self):
        assert Scopes.CORE == ["trustscore:read", "reports:read"]
        assert Scopes.SKU1 == ["evaluate:run", "score:read", "redteam:run"]
        assert Scopes.SKU2 == ["telemetry:write", "telemetry:read", "datascan:run"]
        assert Scopes.SKU3 == ["govern:enforce", "agent:read", "edge:enroll"]

    def test_all(self):
        assert len(Scopes.all()) == 11
        assert "trustscore:read" in Scopes.all()
        assert "edge:enroll" in Scopes.all()

    def test_as_string(self):
        assert Scopes.as_string([Scopes.TRUSTSCORE_READ, Scopes.EVALUATE_RUN]) == (
            "trustscore:read evaluate:run"
        )
        assert Scopes.as_string([]) == ""


# --------------------------------------------------------------------------- #
# TokenResponse model
# --------------------------------------------------------------------------- #


class TestTokenResponse:
    def test_minimal_client_credentials(self):
        token = TokenResponse(access_token="abc", expires_in=3600, scope="trustscore:read")
        assert token.access_token == "abc"
        assert token.token_type == "Bearer"
        assert token.expires_in == 3600
        assert token.refresh_token is None
        assert token.scopes == ["trustscore:read"]

    def test_with_refresh_token(self):
        token = TokenResponse(
            access_token="abc", expires_in=3600, refresh_token="r-123", scope=None
        )
        assert token.refresh_token == "r-123"
        assert token.scopes == []


# --------------------------------------------------------------------------- #
# OAuthClientCredentials
# --------------------------------------------------------------------------- #


class TestOAuthClientCredentials:
    def test_requires_credentials(self):
        with pytest.raises(ValueError, match="client_id is required"):
            OAuthClientCredentials(client_id="", client_secret="s", base_url=BASE_URL)
        with pytest.raises(ValueError, match="client_secret is required"):
            OAuthClientCredentials(client_id="c", client_secret="", base_url=BASE_URL)
        with pytest.raises(ValueError, match="base_url is required"):
            OAuthClientCredentials(client_id="c", client_secret="s", base_url="")

    @patch("trustmodel.oauth.auth.requests.post")
    def test_fetches_token(self, mock_post):
        mock_post.return_value = _token_resp(
            json_data={
                "access_token": "tok-1",
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": "trustscore:read",
            }
        )
        auth = OAuthClientCredentials(
            client_id="c",
            client_secret="s",
            base_url=BASE_URL,
            scopes=[Scopes.TRUSTSCORE_READ],
            resource="https://api.trustmodel.ai",
        )
        assert auth.get_token() == "tok-1"

        # Verify endpoint + form body.
        args, kwargs = mock_post.call_args
        assert args[0] == "https://api.trustmodel.ai/mcp/oauth/token"
        data = kwargs["data"]
        assert data["grant_type"] == "client_credentials"
        assert data["client_id"] == "c"
        assert data["client_secret"] == "s"
        assert data["scope"] == "trustscore:read"
        assert data["resource"] == "https://api.trustmodel.ai"
        assert kwargs["headers"]["Content-Type"] == "application/x-www-form-urlencoded"

    @patch("trustmodel.oauth.auth.requests.post")
    def test_caches_token(self, mock_post):
        mock_post.return_value = _token_resp(
            json_data={"access_token": "tok-1", "expires_in": 3600}
        )
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)

        assert auth.get_token() == "tok-1"
        assert auth.get_token() == "tok-1"
        # Second call should hit the cache, not the network.
        assert mock_post.call_count == 1

    @patch("trustmodel.oauth.auth.requests.post")
    def test_refetches_when_expired(self, mock_post):
        mock_post.side_effect = [
            _token_resp(json_data={"access_token": "tok-1", "expires_in": 3600}),
            _token_resp(json_data={"access_token": "tok-2", "expires_in": 3600}),
        ]
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)

        assert auth.get_token() == "tok-1"
        # Force the cached token past the safety margin.
        auth._expires_at = 0.0
        assert auth.get_token() == "tok-2"
        assert mock_post.call_count == 2

    @patch("trustmodel.oauth.auth.requests.post")
    def test_force_refresh(self, mock_post):
        mock_post.side_effect = [
            _token_resp(json_data={"access_token": "tok-1", "expires_in": 3600}),
            _token_resp(json_data={"access_token": "tok-2", "expires_in": 3600}),
        ]
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        assert auth.get_token() == "tok-1"
        assert auth.get_token(force_refresh=True) == "tok-2"
        assert mock_post.call_count == 2

    @patch("trustmodel.oauth.auth.requests.post")
    def test_no_scope_or_resource_omitted(self, mock_post):
        mock_post.return_value = _token_resp(
            json_data={"access_token": "tok-1", "expires_in": 3600}
        )
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        auth.get_token()
        data = mock_post.call_args[1]["data"]
        assert "scope" not in data
        assert "resource" not in data

    @patch("trustmodel.oauth.auth.requests.post")
    def test_authorization_header(self, mock_post):
        mock_post.return_value = _token_resp(
            json_data={"access_token": "tok-1", "expires_in": 3600}
        )
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        assert auth.authorization_header() == "Bearer tok-1"

    @patch("trustmodel.oauth.auth.requests.post")
    def test_4xx_raises_authentication_error(self, mock_post):
        mock_post.return_value = _token_resp(
            status_code=401,
            json_data={"error": "invalid_client", "error_description": "bad secret"},
        )
        auth = OAuthClientCredentials(client_id="c", client_secret="bad", base_url=BASE_URL)
        with pytest.raises(AuthenticationError, match="invalid_client"):
            auth.get_token()

    @patch("trustmodel.oauth.auth.requests.post")
    def test_5xx_raises_trustmodel_error(self, mock_post):
        mock_post.return_value = _token_resp(status_code=503, json_data={"error": "server_error"})
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        with pytest.raises(TrustModelError):
            auth.get_token()

    # TRUS-2170: valid JSON that is not an object raised a raw TypeError or
    # AttributeError, outside the SDK's exception types.
    @staticmethod
    def _raw_json_resp(status_code, value):
        resp = Mock()
        resp.status_code = status_code
        resp.json.return_value = value
        resp.text = ""
        return resp

    @pytest.mark.parametrize(
        "value", [["SYNTHETIC-SECRET"], "SYNTHETIC-SECRET", None, 7, True], ids=repr
    )
    @patch("trustmodel.oauth.auth.requests.post")
    def test_2xx_non_object_raises_trustmodel_error(self, mock_post, value):
        mock_post.return_value = self._raw_json_resp(200, value)
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        with pytest.raises(TrustModelError, match="not an object") as info:
            auth.get_token()
        assert not isinstance(info.value, AuthenticationError)
        assert "SYNTHETIC-SECRET" not in str(info.value)

    @pytest.mark.parametrize("value", [["invalid_client"], "invalid_client", None, 7], ids=repr)
    @patch("trustmodel.oauth.auth.requests.post")
    def test_4xx_non_object_raises_authentication_error(self, mock_post, value):
        mock_post.return_value = self._raw_json_resp(401, value)
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        with pytest.raises(AuthenticationError, match="HTTP 401"):
            auth.get_token()

    @patch("trustmodel.oauth.auth.requests.post")
    def test_5xx_non_object_raises_trustmodel_error(self, mock_post):
        mock_post.return_value = self._raw_json_resp(503, ["server_error"])
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        with pytest.raises(TrustModelError, match="HTTP 503") as info:
            auth.get_token()
        assert not isinstance(info.value, AuthenticationError)


# --------------------------------------------------------------------------- #
# PKCE helpers
# --------------------------------------------------------------------------- #


class TestPKCE:
    def test_generate_pkce_pair(self):
        pair = generate_pkce_pair()
        assert isinstance(pair, PKCEChallenge)
        assert pair.code_challenge_method == "S256"
        # Verifier length must be 43..128 (RFC 7636).
        assert 43 <= len(pair.code_verifier) <= 128
        # No base64 padding in either value.
        assert "=" not in pair.code_verifier
        assert "=" not in pair.code_challenge

    def test_challenge_is_s256_of_verifier(self):
        pair = generate_pkce_pair()
        expected = (
            base64.urlsafe_b64encode(hashlib.sha256(pair.code_verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        assert pair.code_challenge == expected

    def test_pairs_are_unique(self):
        assert generate_pkce_pair().code_verifier != generate_pkce_pair().code_verifier


# --------------------------------------------------------------------------- #
# PKCEAuthorizationCode
# --------------------------------------------------------------------------- #


class TestPKCEAuthorizationCode:
    @pytest.fixture
    def flow(self):
        return PKCEAuthorizationCode(
            client_id="pub-client",
            base_url=BASE_URL,
            redirect_uri="https://app.example.com/cb",
        )

    def test_requires_args(self):
        with pytest.raises(ValueError, match="client_id is required"):
            PKCEAuthorizationCode(client_id="", base_url=BASE_URL, redirect_uri="x")
        with pytest.raises(ValueError, match="redirect_uri is required"):
            PKCEAuthorizationCode(client_id="c", base_url=BASE_URL, redirect_uri="")

    def test_create_authorization_url(self, flow):
        result = flow.create_authorization_url(
            scopes=[Scopes.TRUSTSCORE_READ, Scopes.EVALUATE_RUN],
            state="xyz",
        )
        url = result["authorization_url"]
        assert url.startswith("https://api.trustmodel.ai/mcp/oauth/authorize?")
        assert "response_type=code" in url
        assert "client_id=pub-client" in url
        assert "code_challenge_method=S256" in url
        assert "state=xyz" in url
        assert "scope=trustscore%3Aread+evaluate%3Arun" in url
        assert result["state"] == "xyz"
        assert len(result["code_verifier"]) >= 43

    def test_create_authorization_url_generates_state(self, flow):
        result = flow.create_authorization_url()
        assert result["state"]
        assert "state=" in result["authorization_url"]

    @patch("trustmodel.oauth.auth.requests.post")
    def test_exchange_code(self, mock_post, flow):
        mock_post.return_value = _token_resp(
            json_data={
                "access_token": "acc-1",
                "expires_in": 3600,
                "refresh_token": "ref-1",
                "scope": "trustscore:read",
            }
        )
        token = flow.exchange_code(code="auth-code", code_verifier="verifier-123")
        assert isinstance(token, TokenResponse)
        assert token.access_token == "acc-1"
        assert token.refresh_token == "ref-1"

        data = mock_post.call_args[1]["data"]
        assert data["grant_type"] == "authorization_code"
        assert data["code"] == "auth-code"
        assert data["code_verifier"] == "verifier-123"
        assert data["redirect_uri"] == "https://app.example.com/cb"
        assert data["client_id"] == "pub-client"

    @patch("trustmodel.oauth.auth.requests.post")
    def test_refresh(self, mock_post, flow):
        mock_post.return_value = _token_resp(
            json_data={
                "access_token": "acc-2",
                "expires_in": 3600,
                "refresh_token": "ref-2",
            }
        )
        token = flow.refresh(refresh_token="ref-1")
        assert token.access_token == "acc-2"
        assert token.refresh_token == "ref-2"  # rotated

        data = mock_post.call_args[1]["data"]
        assert data["grant_type"] == "refresh_token"
        assert data["refresh_token"] == "ref-1"


# --------------------------------------------------------------------------- #
# Client integration
# --------------------------------------------------------------------------- #


class TestClientOAuthIntegration:
    def test_api_key_and_auth_mutually_exclusive(self):
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        with pytest.raises(ValidationError, match="not both"):
            trustmodel.TrustModelClient(api_key="tm-key", auth=auth)

    def test_requires_some_auth(self):
        with pytest.raises(ValidationError, match="api_key|edge_url"):
            trustmodel.TrustModelClient()

    def test_api_key_auth_unchanged(self):
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        assert client._session.headers["Authorization"] == "Bearer tm-test-key"
        assert client._auth is None

    def test_oauth_auth_no_static_header(self):
        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        client = trustmodel.TrustModelClient(auth=auth)
        # OAuth clients must not pin a static Authorization header.
        assert "Authorization" not in client._session.headers
        assert client._base_url == BASE_URL
        assert client._auth is auth

    def test_from_oauth_client_credentials(self):
        client = trustmodel.TrustModelClient.from_oauth_client_credentials(
            client_id="c",
            client_secret="s",
            base_url=BASE_URL,
            scopes=[Scopes.TRUSTSCORE_READ],
        )
        assert isinstance(client._auth, OAuthClientCredentials)
        assert client._base_url == BASE_URL

    @patch("trustmodel.oauth.auth.requests.post")
    @patch("trustmodel.client.requests.Session.request")
    def test_oauth_token_attached_per_request(self, mock_request, mock_post):
        mock_post.return_value = _token_resp(
            json_data={"access_token": "tok-xyz", "expires_in": 3600}
        )
        resp = Mock()
        resp.status_code = 200
        resp.json.return_value = {"ok": True}
        mock_request.return_value = resp

        auth = OAuthClientCredentials(client_id="c", client_secret="s", base_url=BASE_URL)
        client = trustmodel.TrustModelClient(auth=auth)
        client.get("/sdk/v1/ping/")

        # The per-request headers carry the bearer token.
        headers = mock_request.call_args[1]["headers"]
        assert headers["Authorization"] == "Bearer tok-xyz"
