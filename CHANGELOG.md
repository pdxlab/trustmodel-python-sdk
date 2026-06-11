# Changelog

All notable changes to the TrustModel Python SDK will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/## [Unreleased]/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v## [Unreleased].html).

## [Unreleased]

### Added
- OAuth 2.1 client support (TRUS-1187, EPIC TRUS-1183 Connected Apps):
  - `OAuthClientCredentials` auth provider — fetches, caches, and transparently
    refreshes access tokens via the `client_credentials` grant.
  - `TrustModelClient(auth=...)` and `TrustModelClient.from_oauth_client_credentials(...)`.
  - `PKCEAuthorizationCode` helpers for interactive apps: authorization-URL
    builder, `exchange_code()`, and `refresh()` (S256 PKCE).
  - `generate_pkce_pair()` and `Scopes` constants for the full scope taxonomy.
  - `TokenResponse` model.
- Dynamic version management using package metadata
- Version utilities module with deprecation warnings
- Automatic User-Agent generation with dynamic version
- bump2version tool for automated version management
- Comprehensive version management infrastructure

### Changed
- User-Agent header now uses dynamic version instead of hardcoded value
- Version is now loaded from package metadata instead of hardcoded in __init__.py

## [v## [Unreleased]] - 2024-01-16

### Added
- Initial release of TrustModel Python SDK
- TrustModelClient for API interactions
- Support for model evaluations (create, list, get, status)
- Custom endpoint evaluation support
- Credit management and checking
- Configuration management
- Comprehensive error handling with custom exceptions
- Type hints and full mypy compatibility
- Support for Python 3.9-3.12
- Automatic retries with exponential backoff
- API key validation and secure authentication
- Test suite with 89%+ coverage
- CI/CD pipeline with GitHub Actions

### API Endpoints
- `client.models.list()` - List available AI models
- `client.models.get()` - Get specific model information
- `client.evaluations.create()` - Create new evaluations
- `client.evaluations.create_custom_endpoint()` - Evaluate custom endpoints
- `client.evaluations.list()` - List evaluations with filtering
- `client.evaluations.get()` - Get evaluation details
- `client.evaluations.get_status()` - Get evaluation status
- `client.credits.check()` - Check credit balance
- `client.config.get_defaults()` - Get evaluation configuration

### Dependencies
- requests>=2.25.0,<3.0.0
- pydantic>=## [Unreleased],<3.0.0
- typing-extensions>=4.0.0
- python-dateutil>=2.8.0

### Development Dependencies
- pytest>=7.0.0
- pytest-cov>=4.0.0
- black>=23.0.0
- isort>=5.12.0
- mypy>=1.5.0
- ruff>=## [Unreleased]
- types-requests>=2.25.0
- bump2version>=## [Unreleased]