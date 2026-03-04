# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 🚨 CRITICAL: Code Quality Requirements

### **MANDATORY: Run Local Tests Before ANY Commit**

You MUST run these scripts before committing. They prevent ALL CI failures:

```bash
# 1. Auto-fix formatting issues instantly
./scripts/quick-fix.sh

# 2. Run COMPLETE CI validation (same as GitHub Actions)
./scripts/test-all.sh

# 3. ONLY commit when script shows "🎉 ALL CHECKS PASSED!"
git add . && git commit -m "Your message" && git push
```

### **Code Style Requirements (NON-NEGOTIABLE)**
- ✅ All code must pass `black` formatting
- ✅ All code must pass `isort` import sorting
- ✅ All code must pass `ruff` linting
- ✅ All code must pass `mypy` type checking with NO errors
- ✅ All tests must pass with 80%+ coverage
- ✅ Package must build and validate successfully

### **GitHub Actions Optimization**
Our CI is optimized to prevent version-specific failures:
- **Lint & Type Check**: Single Python 3.11 (consistent results)
- **Test Functionality**: Python 3.7, 3.8, 3.9, 3.10, 3.11, 3.12 (compatibility)
- **No More CI Failures**: Local scripts catch everything first!

## Essential Development Commands

```bash
# Install dependencies (pip-based workflow)
pip install -e ".[dev]"
pip install build twine bump2version

# Code quality checks (ALWAYS use scripts!)
./scripts/quick-fix.sh     # Auto-fix common issues
./scripts/test-all.sh      # Complete validation

# Version management and release
bump2version patch|minor|major  # Update version
git tag v$(grep version pyproject.toml | head -1 | cut -d'"' -f2)
git push origin main && git push origin v$(tag-name)  # Trigger release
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
- Python 3.7+ support with type hints throughout (using `from __future__ import annotations`)
- Coverage requirement: 80% minimum

### Testing Strategy
- Comprehensive test suite in `tests/` using pytest
- Mock external API calls using unittest.mock
- Pydantic model validation testing
- Version utility testing with 95% coverage
- CI runs tests across Python 3.7-3.12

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

## 🔧 Coding Patterns & Best Practices

### **API Compatibility Handling**
Always handle differences between development and production APIs:

```python
# Flexible field validation for API compatibility
@field_validator("field_name", mode="before")
@classmethod
def validate_field(cls, v: Union[int, str, None]) -> Optional[int]:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            return int(v)
        except ValueError:
            return None
    return int(v)  # Don't add unreachable return statements

# Handle different API response formats
if isinstance(response, dict) and "results" in response:
    data = response["results"]  # Production format
else:
    data = response.get("key", [])  # Development/fallback format
```

### **Type Safety Requirements**
- Use proper Union types for flexible inputs
- Make fields Optional when API responses vary
- Avoid unreachable code that mypy will flag
- Handle None values gracefully

### **Rich Console Integration**
When displaying data with Rich library:
```python
# Convert integers to strings for Rich tables
eval_table.add_row("Evaluation ID", str(evaluation.id))  # NOT evaluation.id
```

### **Code Style Rules**
- **NO comments** unless explicitly requested by user
- Follow existing patterns in the codebase
- Use Pydantic models for all data structures
- Handle both `tm_` and `tm-dev-` API key prefixes
- Make vendor_identifier and similar fields Optional for dev API compatibility

### **Testing Strategy**
- Test core functionality across all Python versions
- Use consistent linting on single Python version
- Mock external API calls in tests
- Maintain 80%+ test coverage
- Local validation prevents CI failures

## 🎯 Development Workflow Summary

1. **Write code** following existing patterns
2. **Auto-fix issues**: `./scripts/quick-fix.sh`
3. **Validate completely**: `./scripts/test-all.sh`
4. **Commit only on success**: `🎉 ALL CHECKS PASSED!`
5. **No more CI failures ever!** 🚀