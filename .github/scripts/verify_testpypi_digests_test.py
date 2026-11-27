"""Offline tests for verify_testpypi_digests.py (TRUS-2639).

TestPyPI is never contacted: testpypi_digests() is replaced per test.
Run: python .github/scripts/verify_testpypi_digests_test.py
"""

import contextlib
import hashlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "verify_testpypi_digests", Path(__file__).with_name("verify_testpypi_digests.py")
)
verify = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verify)

WHL, SDIST = "trustmodel-9.9.9-py3-none-any.whl", "trustmodel-9.9.9.tar.gz"
BODY = {WHL: b"wheel-bytes", SDIST: b"sdist-bytes"}
DIGESTS = {name: hashlib.sha256(data).hexdigest() for name, data in BODY.items()}


class VerifyTestPyPIDigests(unittest.TestCase):
    def run_main(self, version, listing, files):
        """listing: dict of filename -> sha256, or an exception to raise. files: None = no dist dir."""
        tmp = Path(tempfile.mkdtemp())
        dist = tmp / "dist"
        if files is not None:
            dist.mkdir()
            for name, data in files.items():
                (dist / name).write_bytes(data)

        def fake(_version):
            if isinstance(listing, Exception):
                raise listing
            return dict(listing)

        original = verify.testpypi_digests
        verify.testpypi_digests = fake
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return verify.main(["verify", version, str(dist)])
        finally:
            verify.testpypi_digests = original

    # -- passes only when the files are byte-identical ---------------------
    def test_identical_files_pass(self):
        self.assertEqual(self.run_main("9.9.9", DIGESTS, BODY), 0)

    def test_one_changed_byte_fails(self):
        self.assertEqual(self.run_main("9.9.9", DIGESTS, {WHL: BODY[WHL], SDIST: BODY[SDIST] + b"x"}), 1)

    def test_swapped_contents_fail(self):
        self.assertEqual(self.run_main("9.9.9", DIGESTS, {WHL: BODY[SDIST], SDIST: BODY[WHL]}), 1)

    def test_digest_differing_after_a_prefix_fails(self):
        near = dict(DIGESTS)
        d = near[SDIST]
        near[SDIST] = d[:8] + ("0" if d[8] != "0" else "1") + d[9:]
        self.assertEqual(self.run_main("9.9.9", near, BODY), 1)

    # -- the file set must match exactly -----------------------------------
    def test_extra_local_file_fails(self):
        self.assertEqual(self.run_main("9.9.9", DIGESTS, {**BODY, "notes.txt": b"hi"}), 1)

    def test_missing_local_file_fails(self):
        self.assertEqual(self.run_main("9.9.9", DIGESTS, {WHL: BODY[WHL]}), 1)

    def test_missing_dist_dir_fails(self):
        self.assertEqual(self.run_main("9.9.9", DIGESTS, None), 1)

    # -- fails closed when TestPyPI gives nothing to compare ----------------
    def test_empty_listing_fails(self):
        self.assertEqual(self.run_main("9.9.9", {}, BODY), 1)

    def test_unreachable_listing_fails(self):
        self.assertEqual(self.run_main("9.9.9", OSError("HTTP Error 404: Not Found"), BODY), 1)

    # -- version must be exactly X.Y.Z --------------------------------------
    def test_version_with_shell_metacharacters_rejected(self):
        self.assertEqual(self.run_main("9.9.9;id", DIGESTS, BODY), 2)

    def test_version_with_trailing_newline_rejected(self):
        self.assertEqual(self.run_main("9.9.9\n", DIGESTS, BODY), 2)

    def test_short_version_rejected(self):
        self.assertEqual(self.run_main("9.9", DIGESTS, BODY), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
