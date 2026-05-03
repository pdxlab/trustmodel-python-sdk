"""
SplunkEndpoint — direct-push integration with a customer's Splunk HTTP Event
Collector and (optionally) Splunk's REST search API.

Unlike :class:`GalileoEndpoint`, where heavy lifting happens on the TrustModel
backend, the Splunk endpoint posts straight from the SDK to the customer's
own Splunk. This avoids a TrustModel-side proxy hop and keeps customer trace
data on customer infrastructure.

Usage::

    from trustmodel import TrustModelClient

    client = TrustModelClient(api_key="tm-...")

    # Configure once
    client.splunk.configure(
        hec_url="https://splunk.customer.com:8088",
        hec_token="00000000-0000-0000-0000-000000000000",
        index="trustmodel",
    )

    # Verify
    test = client.splunk.test_connection()
    assert test.valid

    # Push an evaluation event
    client.splunk.send_event(
        sourcetype="trustmodel:evaluation",
        payload={"trust_score": 87.5, "model_id": "gpt-4-turbo", "framework": "EU-AI-Act"},
    )

Auto-init wires this up automatically when ``SPLUNK_HEC_TOKEN`` /
``SPLUNK_HEC_URL`` env vars are present, or when explicitly passed::

    trustmodel.auto_init(
        api_key="tm-...",
        splunk={"hec_url": "...", "hec_token": "..."},
    )

TRUS-792 (EPIC TRUS-783).
"""

from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING, Any, Dict, Optional

import requests

from ..models.splunk import (
    SplunkConnectionTest,
    SplunkHECConfig,
    SplunkQueryResult,
    SplunkSearchConfig,
    SplunkSendResult,
    SplunkSourceType,
)

if TYPE_CHECKING:
    from ..client import TrustModelClient

logger = logging.getLogger(__name__)

HEC_PATH_EVENT = "/services/collector/event"
HEC_PATH_RAW = "/services/collector/raw"
SEARCH_PATH_JOBS = "/services/search/jobs"


class SplunkEndpoint:
    """Splunk integration — direct push to customer HEC + optional search API.

    Mounted as: ``client.splunk``
    """

    SourceType = SplunkSourceType

    def __init__(self, client: TrustModelClient) -> None:
        self._client = client
        self._hec_config: Optional[SplunkHECConfig] = None
        self._search_config: Optional[SplunkSearchConfig] = None

    # ------------------------------------------------------------------ #
    # Configuration
    # ------------------------------------------------------------------ #

    def configure(
        self,
        hec_url: Optional[str] = None,
        hec_token: Optional[str] = None,
        *,
        index: Optional[str] = None,
        source: str = "trustmodel",
        host: str = "trustmodel-sdk",
        verify_tls: bool = True,
        timeout_secs: float = 10.0,
        # Search API (optional, only needed if you call .query())
        search_url: Optional[str] = None,
        search_token: Optional[str] = None,
        search_verify_tls: bool = True,
        search_timeout_secs: float = 30.0,
    ) -> None:
        """Configure HEC (and optionally Search API) for this client.

        Provide ``hec_url`` + ``hec_token`` to enable :meth:`send_event`.
        Provide ``search_url`` + ``search_token`` to enable :meth:`query`.

        Calling :meth:`configure` again overwrites the previous configuration.
        """
        if hec_url and hec_token:
            self._hec_config = SplunkHECConfig(
                hec_url=hec_url,
                hec_token=hec_token,
                index=index,
                source=source,
                host=host,
                verify_tls=verify_tls,
                timeout_secs=timeout_secs,
            )
        if search_url and search_token:
            self._search_config = SplunkSearchConfig(
                search_url=search_url,
                search_token=search_token,
                verify_tls=search_verify_tls,
                timeout_secs=search_timeout_secs,
            )

    @property
    def is_configured(self) -> bool:
        """True if HEC has been configured for direct-push."""
        return self._hec_config is not None

    # ------------------------------------------------------------------ #
    # Send event
    # ------------------------------------------------------------------ #

    def send_event(
        self,
        sourcetype: str,
        payload: Dict[str, Any],
        *,
        index: Optional[str] = None,
        source: Optional[str] = None,
        host: Optional[str] = None,
        timestamp: Optional[float] = None,
        raw_mode: bool = False,
    ) -> SplunkSendResult:
        """POST a single event to the customer's Splunk HEC.

        Args:
            sourcetype: Splunk sourcetype, e.g. ``"trustmodel:evaluation"``.
                See :class:`SplunkSourceType` for canonical values.
            payload: Event body. Should be JSON-serialisable.
            index: Override the default index for this event.
            source: Override the default source.
            host: Override the default host.
            timestamp: Override the event time (epoch seconds).
            raw_mode: If True, post to ``/services/collector/raw`` instead of
                ``/event``.

        Returns:
            :class:`SplunkSendResult` with status code and body.

        Raises:
            RuntimeError: If :meth:`configure` has not been called.
            requests.HTTPError: For 4xx/5xx responses.
        """
        if self._hec_config is None:
            raise RuntimeError(
                "Splunk HEC is not configured. Call client.splunk.configure(hec_url=..., "
                "hec_token=...) first."
            )

        cfg = self._hec_config
        path = HEC_PATH_RAW if raw_mode else HEC_PATH_EVENT
        url = f"{cfg.hec_url.rstrip('/')}{path}"
        headers = {
            "Authorization": f"Splunk {cfg.hec_token}",
            "Content-Type": "application/json",
        }

        if raw_mode:
            body = json.dumps(payload)
        else:
            envelope: Dict[str, Any] = {
                "event": payload,
                "sourcetype": sourcetype,
                "source": source or cfg.source,
                "host": host or cfg.host,
                "time": timestamp if timestamp is not None else time.time(),
            }
            if index or cfg.index:
                envelope["index"] = index or cfg.index
            body = json.dumps(envelope)

        logger.debug("Splunk HEC POST", extra={"url": url, "sourcetype": sourcetype})

        response = requests.post(
            url,
            data=body.encode("utf-8"),
            headers=headers,
            timeout=cfg.timeout_secs,
            verify=cfg.verify_tls,
        )
        accepted = 200 <= response.status_code < 300
        return SplunkSendResult(
            accepted=accepted,
            status_code=response.status_code,
            text=response.text[:500] if response.text else None,
        )

    # ------------------------------------------------------------------ #
    # Connection test
    # ------------------------------------------------------------------ #

    def test_connection(self) -> SplunkConnectionTest:
        """Validate the HEC URL + token by sending a tiny health-check event.

        Returns:
            :class:`SplunkConnectionTest`. ``valid`` is True iff HEC accepted.
        """
        if self._hec_config is None:
            return SplunkConnectionTest(
                valid=False,
                error="Splunk HEC is not configured. Call client.splunk.configure(...) first.",
            )

        try:
            result = self.send_event(
                sourcetype=SplunkSourceType.EVALUATION,
                payload={
                    "vendor_product": "TrustModel",
                    "event_type": "connection.test",
                    "message": "TrustModel SDK connection test",
                },
            )
            return SplunkConnectionTest(
                valid=result.accepted,
                status_code=result.status_code,
                error=None if result.accepted else f"HEC returned {result.status_code}: {result.text}",
            )
        except requests.RequestException as exc:
            return SplunkConnectionTest(valid=False, error=str(exc))

    # ------------------------------------------------------------------ #
    # Search (optional)
    # ------------------------------------------------------------------ #

    def query(
        self,
        spl: str,
        *,
        earliest_time: str = "-15m",
        latest_time: str = "now",
        max_results: int = 100,
    ) -> SplunkQueryResult:
        """Run a synchronous SPL search against the customer's Splunk.

        Requires that :meth:`configure` was called with ``search_url`` and
        ``search_token``. Uses Splunk's REST ``/services/search/jobs/export``
        for one-shot, JSON-streamed results.

        Args:
            spl: SPL query string. ``search`` prefix added if missing.
            earliest_time: Splunk time-range earliest (default: -15m).
            latest_time: Splunk time-range latest (default: now).
            max_results: Cap on returned rows.

        Returns:
            :class:`SplunkQueryResult` with parsed result rows.

        Raises:
            RuntimeError: If search API is not configured.
        """
        if self._search_config is None:
            raise RuntimeError(
                "Splunk search API is not configured. Call client.splunk.configure(..., "
                "search_url=..., search_token=...) first."
            )

        cfg = self._search_config
        url = f"{cfg.search_url.rstrip('/')}/services/search/jobs/export"
        headers = {"Authorization": f"Bearer {cfg.search_token}"}
        spl_normalized = spl if spl.lstrip().lower().startswith("search ") else f"search {spl}"
        data = {
            "search": spl_normalized,
            "earliest_time": earliest_time,
            "latest_time": latest_time,
            "output_mode": "json",
            "count": str(max_results),
        }

        response = requests.post(
            url,
            data=data,
            headers=headers,
            timeout=cfg.timeout_secs,
            verify=cfg.verify_tls,
            stream=True,
        )
        response.raise_for_status()

        rows: list[Dict[str, Any]] = []
        for line in response.iter_lines(decode_unicode=True):
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            result = obj.get("result")
            if isinstance(result, dict):
                rows.append(result)
                if len(rows) >= max_results:
                    break

        return SplunkQueryResult(results=rows, is_done=True)


__all__ = ["SplunkEndpoint"]
