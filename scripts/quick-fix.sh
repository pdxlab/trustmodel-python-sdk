#!/bin/bash
# Quick fix script - auto-fixes common CI issues
echo "🔧 Auto-fixing CI issues..."

# Auto-fix formatting and linting
black src/ tests/
isort src/ tests/
ruff check --fix src/ tests/ || true

echo "✅ Fixes applied! Run git diff to see changes."