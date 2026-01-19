#!/usr/bin/env python3
"""
Example demonstrating version management features in TrustModel Python SDK.
"""

import trustmodel
from trustmodel.utils import (
    get_version,
    check_for_updates,
    check_compatibility,
    compare_versions,
    get_debug_info,
    deprecated
)


def main():
    """Demonstrate version management features."""
    print("=== TrustModel SDK Version Management Demo ===\n")

    # 1. Get current version
    print(f"1. Current SDK Version: {get_version()}")

    # 2. Check for updates
    print("\n2. Checking for updates...")
    update_info = check_for_updates()
    if update_info:
        if update_info["update_available"]:
            print(f"   📦 Update available!")
            print(f"   Current: {update_info['current_version']}")
            print(f"   Latest:  {update_info['latest_version']}")
            print(f"   Download: {update_info['release_url']}")
        else:
            print(f"   ✅ You're using the latest version ({update_info['current_version']})")
    else:
        print("   ⚠️  Could not check for updates (offline or API error)")

    # 3. Version comparison
    print("\n3. Version Comparison Examples:")
    versions_to_compare = [
        ("0.1.0", "0.2.0"),
        ("1.0.0", "0.9.9"),
        ("2.1.3", "2.1.3")
    ]

    for v1, v2 in versions_to_compare:
        comparison = compare_versions(v1, v2)
        if comparison < 0:
            result = f"{v1} < {v2}"
        elif comparison > 0:
            result = f"{v1} > {v2}"
        else:
            result = f"{v1} == {v2}"
        print(f"   {result}")

    # 4. Compatibility checking
    print("\n4. Compatibility Checking:")
    print(f"   SDK >= 0.1.0: {check_compatibility('0.1.0')}")
    print(f"   SDK >= 1.0.0: {check_compatibility('1.0.0')}")
    print(f"   0.1.0 <= SDK < 1.0.0: {check_compatibility('0.1.0', '1.0.0')}")

    # 5. Debug information
    print("\n5. Debug Information:")
    debug_info = get_debug_info()
    for key, value in debug_info.items():
        if key == "python_version":
            # Truncate long Python version string
            value = value.split()[0]
        print(f"   {key}: {value}")

    # 6. Demonstrate deprecation warnings
    print("\n6. Deprecation Warning Demo:")
    print("   (The following function will show a deprecation warning)")

    @deprecated("Use new_function() instead", version="0.2.0", removal_version="1.0.0")
    def old_function():
        """An old function that's deprecated."""
        return "This function is deprecated"

    result = old_function()
    print(f"   Result: {result}")

    # 7. Initialize TrustModel client (version info is sent in User-Agent)
    print("\n7. TrustModel Client Initialization:")
    try:
        # Note: This will fail without a valid API key, but demonstrates version usage
        client = trustmodel.TrustModelClient(api_key="tm-demo-key-invalid")
        print("   ✅ Client initialized (User-Agent includes dynamic version)")
    except Exception as e:
        print(f"   ⚠️  Client initialization failed (expected): {type(e).__name__}")
        print("   Note: User-Agent still includes dynamic version in requests")

    print("\n=== Demo Complete ===")


if __name__ == "__main__":
    main()