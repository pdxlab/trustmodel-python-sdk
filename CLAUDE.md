# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Essential Development Commands

This project uses Poetry for dependency management. Always prefix Python commands with `poetry run`:

```bash
# Install dependencies
poetry install --with dev,docs

# Code quality checks (run before commits)
poetry run ruff check src/ tests/ --fix
poetry run black src/ tests/
poetry run isort src/ tests/
poetry run mypy src/trustmodel

# Run tests
poetry run pytest tests/
poetry run pytest tests/ --cov=src/trustmodel --cov-report=term-missing
poetry run pytest tests/test_version.py::TestVersionUtilities::test_get_version  # Single test

# Build and package
poetry build

# Version management
poetry run python scripts/release.py patch|minor|major
bump2version patch|minor|major  # Alternative method
```

## Architecture Overview

This is a Python SDK for the TrustModel AI evaluation platform with a client-endpoint architecture:

### Core Client Pattern
- **TrustModelClient** (`src/trustmodel/client.py`): Main entry point with automatic retry logic, authentication, and User-Agent management
- **Endpoints**: Each API resource has its own endpoint class in `src/trustmodel/endpoints/`
  - `EvaluationsEndpoint`: Create/manage AI model evaluations
  - `ModelsEndpoint`: List and discover available AI models
  - `CreditsEndpoint`: Monitor API key usage and credits
  - `ConfigEndpoint`: Get evaluation configuration options and validate connections
- **Models**: Pydantic models in `src/trustmodel/models/` for type-safe API responses
- **Exception Hierarchy**: Structured exceptions in `src/trustmodel/exceptions.py` with specific error types

### Version Management System
The SDK includes comprehensive version management (`src/trustmodel/utils/version.py`):
- Dynamic version loading via importlib.metadata with Python <3.8 fallback
- Semantic version comparison and compatibility checking
- Update detection from PyPI
- Deprecation warning system with `@deprecated` decorator
- Release automation via bump2version and GitHub Actions

### Import Pattern
Uses conditional imports for Python version compatibility:
```python
try:
    from importlib.metadata import PackageNotFoundError, version
except ImportError:
    from importlib_metadata import PackageNotFoundError, version  # type: ignore[import-not-found, no-redef]
```

### Configuration Structure
- `pyproject.toml`: Main project configuration with Poetry, test settings, and linting rules
- Line length: 100 characters (Black/Ruff/isort configured)
- Python 3.9+ support with type hints throughout
- Coverage requirement: 80% minimum

### Testing Strategy
- Comprehensive test suite in `tests/` using pytest
- Mock external API calls using unittest.mock
- Pydantic model validation testing
- Version utility testing with 95% coverage
- CI runs tests across Python 3.9-3.12

## Key Implementation Details

### Client Initialization
The main client handles authentication, base URL configuration, timeouts, retry logic, and automatic User-Agent generation including SDK version.

### API Response Handling
All endpoints return Pydantic models for type safety. The client automatically handles common HTTP errors and converts them to domain-specific exceptions.

### Evaluation Workflow
1. Use `client.models.list()` to discover available models
2. Create evaluation with `client.evaluations.create()`
3. Monitor progress with `client.evaluations.get_status()`
4. Retrieve results with `client.evaluations.get()`

### Error Handling Pattern
The SDK uses a hierarchy of exceptions inheriting from `TrustModelError` for structured error handling.