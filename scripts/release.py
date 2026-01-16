#!/usr/bin/env python3
"""
Release script for TrustModel Python SDK.
Automates version bumping and release creation.
"""

import subprocess
import sys
import argparse
from pathlib import Path


def run_command(cmd, check=True, capture_output=False):
    """Run a shell command."""
    print(f"Running: {cmd}")
    if capture_output:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        if check and result.returncode != 0:
            print(f"Command failed: {result.stderr}")
            sys.exit(1)
        return result.stdout.strip()
    else:
        result = subprocess.run(cmd, shell=True)
        if check and result.returncode != 0:
            sys.exit(1)
        return result.returncode


def validate_environment():
    """Validate that we're in a clean git state and have required tools."""
    # Check if we're in a git repo
    try:
        run_command("git rev-parse --git-dir", capture_output=True)
    except subprocess.CalledProcessError:
        print("Error: Not in a git repository")
        sys.exit(1)

    # Check for uncommitted changes
    status = run_command("git status --porcelain", capture_output=True)
    if status:
        print("Error: Working directory has uncommitted changes")
        print("Please commit or stash changes before releasing")
        sys.exit(1)

    # Check if we're on main branch
    branch = run_command("git branch --show-current", capture_output=True)
    if branch != "main":
        print(f"Warning: Currently on branch '{branch}', not 'main'")
        confirm = input("Continue anyway? (y/N): ")
        if confirm.lower() != 'y':
            sys.exit(1)

    # Check if bump2version is available
    try:
        run_command("bump2version --help", capture_output=True)
    except subprocess.CalledProcessError:
        print("Error: bump2version not found. Install with: pip install bump2version")
        sys.exit(1)


def run_tests():
    """Run the test suite."""
    print("Running test suite...")
    run_command("python -m pytest -v --cov=src/trustmodel")


def bump_version(part):
    """Bump the version using bump2version."""
    print(f"Bumping {part} version...")
    run_command(f"bump2version {part}")

    # Get the new version
    with open("pyproject.toml", "r") as f:
        content = f.read()

    for line in content.split('\n'):
        if line.startswith('version = '):
            version = line.split('"')[1]
            print(f"New version: {version}")
            return version

    raise ValueError("Could not find version in pyproject.toml")


def create_release(version_type):
    """Create a new release."""
    validate_environment()

    print(f"Creating {version_type} release...")

    # Run tests first
    run_tests()

    # Bump version
    new_version = bump_version(version_type)

    # Push to remote
    print("Pushing to remote...")
    run_command("git push")
    run_command("git push --tags")

    print(f"Release v{new_version} created successfully!")
    print("GitHub Actions will now:")
    print("1. Run tests on all Python versions")
    print("2. Build and publish to PyPI")
    print("3. Create a GitHub release")
    print(f"Monitor progress at: https://github.com/pdxlab/trustmodel-python-sdk/actions")


def main():
    parser = argparse.ArgumentParser(description="Release TrustModel Python SDK")
    parser.add_argument(
        "version_type",
        choices=["patch", "minor", "major"],
        help="Type of version bump to perform"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without actually doing it"
    )

    args = parser.parse_args()

    if args.dry_run:
        print(f"Would create {args.version_type} release")
        print("Steps that would be performed:")
        print("1. Validate environment (clean git state)")
        print("2. Run test suite")
        print(f"3. Bump {args.version_type} version")
        print("4. Push to remote with tags")
        print("5. Trigger GitHub Actions release workflow")
    else:
        create_release(args.version_type)


if __name__ == "__main__":
    main()