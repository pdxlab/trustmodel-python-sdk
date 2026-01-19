#!/bin/bash
# Complete CI test script - runs all checks locally before pushing
set -e

echo "🚀 Running complete CI validation..."
echo "================================"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Function to print status
print_status() {
    if [ $1 -eq 0 ]; then
        echo -e "${GREEN}✅ $2${NC}"
    else
        echo -e "${RED}❌ $2${NC}"
        exit 1
    fi
}

print_step() {
    echo -e "\n${BLUE}🔍 $1${NC}"
}

# 1. Auto-fix formatting issues
print_step "Auto-fixing code formatting and imports"
black src/ tests/
isort src/ tests/
ruff check --fix src/ tests/ || true
echo -e "${GREEN}✅ Auto-fixes applied${NC}"

# 2. Check formatting (should pass after fixes)
print_step "Checking code formatting"
black --check src/ tests/
print_status $? "Black formatting"

isort --check-only src/ tests/
print_status $? "Import sorting"

ruff check src/ tests/
print_status $? "Ruff linting"

# 3. Type checking
print_step "Type checking with mypy"
mypy src/trustmodel
print_status $? "Type checking"

# 4. Run tests
print_step "Running pytest"
pytest -v --cov=src/trustmodel --cov-report=term-missing
print_status $? "Tests"

# 5. Build package
print_step "Building package"
python -m build --wheel --sdist
print_status $? "Package build"

# 6. Check package
print_step "Validating package"
python -m twine check dist/*
print_status $? "Package validation"

# 7. Test import
print_step "Testing package import"
pip install -e . --quiet
python -c "import trustmodel; print(f'✅ Import successful: trustmodel v{trustmodel.__version__}')"
print_status $? "Package import"

echo -e "\n${GREEN}🎉 ALL CHECKS PASSED! Ready to push!${NC}"
echo -e "${YELLOW}📦 Package files created in dist/${NC}"
echo -e "${YELLOW}🚀 Run: git add . && git commit -m 'message' && git push${NC}"