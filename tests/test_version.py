"""
Tests for version utilities.
"""

import warnings
from unittest.mock import Mock, patch

import pytest

from trustmodel.utils.version import (
    check_compatibility,
    compare_versions,
    deprecate,
    deprecated,
    get_debug_info,
    get_user_agent,
    get_version,
    parse_version,
)


class TestVersionUtilities:
    """Test version-related utilities."""

    def test_get_version(self):
        """Test getting SDK version."""
        version = get_version()
        assert isinstance(version, str)
        assert version  # Should not be empty
        # Should be valid version format (at least have dots)
        assert "." in version

    def test_get_user_agent_default(self):
        """Test default User-Agent generation."""
        agent = get_user_agent()
        assert agent.startswith("trustmodel-python-sdk/")
        assert len(agent.split("/")) == 2

    def test_get_user_agent_with_custom(self):
        """Test User-Agent with custom agent."""
        custom = "MyApp/1.0"
        agent = get_user_agent(custom)
        assert agent.startswith(f"{custom} trustmodel-python-sdk/")

    def test_parse_version_valid(self):
        """Test parsing valid version strings."""
        assert parse_version("1.2.3") == (1, 2, 3)
        assert parse_version("0.1.0") == (0, 1, 0)
        assert parse_version("v2.5.7") == (2, 5, 7)  # With v prefix

    def test_parse_version_invalid(self):
        """Test parsing invalid version strings."""
        with pytest.raises(ValueError):
            parse_version("1.2")  # Too few parts

        with pytest.raises(ValueError):
            parse_version("1.2.3.4")  # Too many parts

        with pytest.raises(ValueError):
            parse_version("a.b.c")  # Non-numeric

        with pytest.raises(ValueError):
            parse_version("")  # Empty string

    def test_compare_versions(self):
        """Test version comparison."""
        # Less than
        assert compare_versions("0.1.0", "0.2.0") == -1
        assert compare_versions("1.0.0", "2.0.0") == -1
        assert compare_versions("1.1.0", "1.2.0") == -1

        # Greater than
        assert compare_versions("0.2.0", "0.1.0") == 1
        assert compare_versions("2.0.0", "1.0.0") == 1
        assert compare_versions("1.2.0", "1.1.0") == 1

        # Equal
        assert compare_versions("1.0.0", "1.0.0") == 0
        assert compare_versions("0.1.0", "v0.1.0") == 0  # With prefix

    def test_check_compatibility_no_constraints(self):
        """Test compatibility check with no constraints."""
        assert check_compatibility() is True

    def test_check_compatibility_min_version(self):
        """Test compatibility check with minimum version."""
        # Should pass if min version is current or lower
        assert check_compatibility("0.0.1") is True

        # Mock a lower version to test failure
        with patch("trustmodel.utils.version.get_version", return_value="0.0.1"):
            assert check_compatibility("1.0.0") is False

    def test_check_compatibility_max_version(self):
        """Test compatibility check with maximum version."""
        # Mock a high current version
        with patch("trustmodel.utils.version.get_version", return_value="2.0.0"):
            assert check_compatibility(max_version="1.0.0") is False

        # Should pass if max version is higher than current
        assert check_compatibility(max_version="99.0.0") is True

    def test_check_compatibility_range(self):
        """Test compatibility check with version range."""
        # Mock specific version
        with patch("trustmodel.utils.version.get_version", return_value="1.5.0"):
            assert check_compatibility("1.0.0", "2.0.0") is True
            assert check_compatibility("2.0.0", "3.0.0") is False
            assert check_compatibility("0.1.0", "1.0.0") is False

    def test_deprecate_warning(self):
        """Test deprecation warning function."""
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            deprecate("This is deprecated")

            assert len(w) == 1
            assert issubclass(w[0].category, DeprecationWarning)
            assert "This is deprecated" in str(w[0].message)

    def test_deprecate_warning_with_versions(self):
        """Test deprecation warning with version information."""
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            deprecate("This is deprecated", version="1.0.0", removal_version="2.0.0")

            assert len(w) == 1
            warning_msg = str(w[0].message)
            assert "deprecated in v1.0.0" in warning_msg
            assert "will be removed in v2.0.0" in warning_msg

    def test_deprecated_decorator(self):
        """Test deprecated decorator."""

        @deprecated("Use new_function instead", version="1.0.0")
        def old_function():
            """An old function."""
            return "result"

        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            result = old_function()

            assert result == "result"
            assert len(w) == 1
            assert "old_function()" in str(w[0].message)
            assert "Use new_function instead" in str(w[0].message)

    def test_deprecated_decorator_preserves_metadata(self):
        """Test that deprecated decorator preserves function metadata."""

        @deprecated("Use new_function instead")
        def old_function():
            """An old function."""
            return "result"

        assert old_function.__name__ == "old_function"
        assert "An old function" in old_function.__doc__
        assert "deprecated" in old_function.__doc__

    def test_get_debug_info(self):
        """Test getting debug information."""
        info = get_debug_info()

        assert isinstance(info, dict)
        assert "sdk_version" in info
        assert "user_agent" in info
        assert "python_version" in info
        assert "platform" in info

        # Verify types
        assert isinstance(info["sdk_version"], str)
        assert isinstance(info["user_agent"], str)
        assert isinstance(info["python_version"], str)
        assert isinstance(info["platform"], str)

    @patch("trustmodel.utils.version.requests.get")
    def test_check_for_updates_success(self, mock_get):
        """Test successful update check."""
        # Import here to avoid circular imports in tests
        from trustmodel.utils.version import check_for_updates

        # Mock successful PyPI response
        mock_response = Mock()
        mock_response.raise_for_status.return_value = None
        mock_response.json.return_value = {"info": {"version": "0.2.0"}}
        mock_get.return_value = mock_response

        with patch("trustmodel.utils.version.get_version", return_value="0.1.0"):
            result = check_for_updates()

            assert result is not None
            assert result["current_version"] == "0.1.0"
            assert result["latest_version"] == "0.2.0"
            assert result["update_available"] is True
            assert "release_url" in result
            assert "changelog_url" in result

    @patch("trustmodel.utils.version.requests.get")
    def test_check_for_updates_no_update(self, mock_get):
        """Test update check when no update is available."""
        from trustmodel.utils.version import check_for_updates

        mock_response = Mock()
        mock_response.raise_for_status.return_value = None
        mock_response.json.return_value = {"info": {"version": "0.1.0"}}
        mock_get.return_value = mock_response

        with patch("trustmodel.utils.version.get_version", return_value="0.1.0"):
            result = check_for_updates()

            assert result is not None
            assert result["update_available"] is False

    @patch("trustmodel.utils.version.requests.get")
    def test_check_for_updates_failure(self, mock_get):
        """Test update check failure handling."""
        import requests

        from trustmodel.utils.version import check_for_updates

        # Mock request failure
        mock_get.side_effect = requests.RequestException("Network error")

        result = check_for_updates()
        assert result is None  # Should fail silently
