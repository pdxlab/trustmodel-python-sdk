#!/bin/bash
# Multi-version test script - tests code against Python 3.7-3.12
# Uses pyenv to manage Python versions

set -e

echo "🚀 Running multi-version CI validation..."
echo "=========================================="

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

print_status() {
    if [ $1 -eq 0 ]; then
        echo -e "${GREEN}✅ $2${NC}"
    else
        echo -e "${RED}❌ $2${NC}"
    fi
}

print_step() {
    echo -e "\n${BLUE}🔍 $1${NC}"
}

VERSIONS="3.7 3.8 3.9 3.10 3.11 3.12"
FAILED_VERSIONS=""
PASSED_COUNT=0
SKIPPED_COUNT=0
LINT_DONE=false

# Check if pyenv is available
if ! command -v pyenv &> /dev/null; then
    echo -e "${RED}❌ pyenv not found. Please install pyenv to test multiple Python versions.${NC}"
    echo -e "   See: https://github.com/pyenv/pyenv#installation"
    exit 1
fi

# Ensure pyenv is initialized
eval "$(pyenv init -)"
eval "$(pyenv init --path)"

# Test each Python version
for version in $VERSIONS; do
    # Check if version is installed
    if ! pyenv versions | grep -qE "^\s*$version"; then
        echo -e "${YELLOW}⏭️  Python $version not found in pyenv, skipping${NC}"
        SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
        continue
    fi

    echo -e "\n${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${BLUE}Testing with Python $version${NC}"
    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"

    # Set local Python version
    pyenv local "$version"

    # Verify version
    ACTUAL_VERSION=$(python --version 2>&1 | cut -d' ' -f2)
    echo "Using Python $ACTUAL_VERSION"

    # Create temporary venv
    VENV_DIR=".venv-test-$version"

    if [ -d "$VENV_DIR" ]; then
        rm -rf "$VENV_DIR"
    fi

    print_step "Creating virtual environment"
    if ! python -m venv "$VENV_DIR"; then
        echo -e "${RED}❌ Failed to create venv for Python $version${NC}"
        FAILED_VERSIONS="$FAILED_VERSIONS $version"
        continue
    fi

    # Activate venv
    source "$VENV_DIR/bin/activate"

    # Upgrade pip
    print_step "Installing dependencies"
    python -m pip install --upgrade pip --quiet 2>&1 | grep -v "already satisfied" || true

    if ! pip install -e ".[dev]" --quiet 2>&1 | grep -v "already satisfied" > /dev/null 2>&1; then
        echo -e "${RED}❌ Failed to install dependencies for Python $version${NC}"
        deactivate
        rm -rf "$VENV_DIR"
        FAILED_VERSIONS="$FAILED_VERSIONS $version"
        continue
    fi

    # Run lint only once
    if [ "$LINT_DONE" = false ]; then
        print_step "Running lint checks (once only)"

        if ! black --check src/ tests/ > /dev/null 2>&1; then
            echo -e "${RED}❌ Black formatting check failed${NC}"
            deactivate
            rm -rf "$VENV_DIR"
            FAILED_VERSIONS="$FAILED_VERSIONS $version"
            continue
        fi
        print_status 0 "Black formatting"

        if ! isort --check-only src/ tests/ > /dev/null 2>&1; then
            echo -e "${RED}❌ isort import check failed${NC}"
            deactivate
            rm -rf "$VENV_DIR"
            FAILED_VERSIONS="$FAILED_VERSIONS $version"
            continue
        fi
        print_status 0 "Import sorting"

        if ! ruff check src/ tests/ > /dev/null 2>&1; then
            echo -e "${RED}❌ Ruff linting check failed${NC}"
            deactivate
            rm -rf "$VENV_DIR"
            FAILED_VERSIONS="$FAILED_VERSIONS $version"
            continue
        fi
        print_status 0 "Ruff linting"

        if ! mypy src/trustmodel > /dev/null 2>&1; then
            echo -e "${RED}❌ Type checking failed${NC}"
            deactivate
            rm -rf "$VENV_DIR"
            FAILED_VERSIONS="$FAILED_VERSIONS $version"
            continue
        fi
        print_status 0 "Type checking"

        LINT_DONE=true
    fi

    # Run tests
    print_step "Running pytest"
    if pytest -v --tb=short 2>&1 | tail -5; then
        print_status 0 "Tests on Python $version"
        PASSED_COUNT=$((PASSED_COUNT + 1))
    else
        print_status 1 "Tests on Python $version"
        FAILED_VERSIONS="$FAILED_VERSIONS $version"
    fi

    # Cleanup
    deactivate
    rm -rf "$VENV_DIR"
done

# Remove .python-version file
rm -f .python-version

# Summary
echo -e "\n${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${BLUE}Test Summary${NC}"
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"

echo -e "Tested: $PASSED_COUNT passed"
if [ $SKIPPED_COUNT -gt 0 ]; then
    echo -e "Skipped: $SKIPPED_COUNT (not installed in pyenv)"
fi

if [ -z "$FAILED_VERSIONS" ]; then
    echo -e "\n${GREEN}🎉 ALL TESTS PASSED!${NC}"
    exit 0
else
    echo -e "\n${RED}❌ Tests failed for:$FAILED_VERSIONS${NC}"
    exit 1
fi
