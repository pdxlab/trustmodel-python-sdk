"""
API endpoint wrappers for the TrustModel SDK.
"""

from .batch_jobs import BatchJobsEndpoint
from .free_scan import FreeScanEndpoint

__all__ = [
    "BatchJobsEndpoint",
    "FreeScanEndpoint",
]
