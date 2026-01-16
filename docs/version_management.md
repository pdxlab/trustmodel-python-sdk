# Version Management

The TrustModel Python SDK includes comprehensive version management features to help developers track versions, manage compatibility, and handle deprecations gracefully.

## Getting Version Information

```python
import trustmodel
from trustmodel.utils import get_version, get_debug_info

# Get current SDK version
print(f"SDK Version: {trustmodel.__version__}")
# or
print(f"SDK Version: {get_version()}")

# Get detailed debug information
debug_info = get_debug_info()
print(f"SDK: {debug_info['sdk_version']}")
print(f"Python: {debug_info['python_version']}")
print(f"Platform: {debug_info['platform']}")
```

## Checking for Updates

```python
from trustmodel.utils import check_for_updates

# Check PyPI for newer versions
update_info = check_for_updates()
if update_info and update_info["update_available"]:
    print(f"Update available: v{update_info['latest_version']}")
    print(f"Download: {update_info['release_url']}")
else:
    print("You're using the latest version!")
```

## Version Compatibility

```python
from trustmodel.utils import check_compatibility, compare_versions

# Check if current version meets requirements
if not check_compatibility("0.2.0"):
    raise RuntimeError("SDK version 0.2.0+ required")

# Check version ranges
if not check_compatibility("0.1.0", "2.0.0"):
    raise RuntimeError("SDK version must be >= 0.1.0 and < 2.0.0")

# Compare versions manually
result = compare_versions("0.1.0", "0.2.0")
if result < 0:
    print("First version is older")
elif result > 0:
    print("First version is newer")
else:
    print("Versions are equal")
```

## Deprecation Handling

### Using the Decorator

```python
from trustmodel.utils import deprecated

@deprecated("Use new_function() instead", version="0.2.0", removal_version="1.0.0")
def old_function():
    """This function is deprecated."""
    return "old result"

# Using this function will show a deprecation warning
result = old_function()
```

### Manual Deprecation Warnings

```python
from trustmodel.utils import deprecate

def some_function():
    deprecate(
        "This feature is deprecated",
        version="0.2.0",
        removal_version="1.0.0"
    )
    # ... rest of function
```

## Release Management

### For SDK Maintainers

The SDK includes automated version management tools:

```bash
# Bump patch version (0.1.0 -> 0.1.1)
python scripts/release.py patch

# Bump minor version (0.1.0 -> 0.2.0)
python scripts/release.py minor

# Bump major version (0.1.0 -> 1.0.0)
python scripts/release.py major

# Dry run to see what would happen
python scripts/release.py minor --dry-run
```

### Manual Version Bumping

```bash
# Install bump2version
pip install bump2version

# Bump version and create git tag
bump2version patch  # or minor, major
```

## Dynamic User-Agent

The SDK automatically includes version information in HTTP requests:

```python
import trustmodel

# User-Agent will be: "trustmodel-python-sdk/0.1.0"
client = trustmodel.TrustModelClient(api_key="your_key")

# Custom User-Agent: "MyApp/1.0 trustmodel-python-sdk/0.1.0"
client = trustmodel.TrustModelClient(
    api_key="your_key",
    user_agent="MyApp/1.0"
)
```

## Best Practices

1. **Check Compatibility**: Use `check_compatibility()` at the start of your application
2. **Handle Deprecations**: Address deprecation warnings promptly
3. **Stay Updated**: Regularly check for SDK updates
4. **Version Pinning**: Pin to specific versions in production
5. **Testing**: Test against multiple SDK versions if needed

## API Reference

- `get_version()` - Get current SDK version
- `get_user_agent(custom)` - Generate User-Agent string
- `check_for_updates()` - Check PyPI for updates
- `check_compatibility(min, max)` - Validate version compatibility
- `compare_versions(v1, v2)` - Compare semantic versions
- `parse_version(version)` - Parse version string into components
- `deprecate(message, version, removal)` - Issue deprecation warning
- `deprecated(message, version, removal)` - Deprecation decorator
- `get_debug_info()` - Get comprehensive debug information