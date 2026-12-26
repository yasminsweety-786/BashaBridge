"""Configurable REST HTTP adapters for real external service integrations.

Reads endpoint URLs and API keys strictly from environment variables (no hardcoded
secrets). When an endpoint URL is not configured, every adapter honestly returns
`NOT_CONNECTED` and never fabricates availability or confirmation IDs.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import httpx

from app.services.integrations.base import (
    AvailabilityResult,
    ExternalExecutionResult,
    ExternalServiceAdapter,
    IntegrationConnectionStatus,
    IntegrationDescriptor,
    QuoteResult,
    SearchResult,
)


class ConfigurableHttpServiceAdapter(ExternalServiceAdapter):
    """Generic authorized REST adapter using Bearer/API-key auth over HTTPS/HTTP."""

    def __init__(
        self,
        service_key: str,
        display_name: str,
        url_env: str,
        api_key_env: str,
        provider_name_env: str,
        default_provider_label: str,
        availability_path: str = "/availability",
        search_path: str = "/search",
        quote_path: str = "/quote",
        execute_path: str = "/execute",
        timeout_seconds: float = 15.0,
    ):
        self.service_key = service_key
        self.display_name = display_name
        self.url_env = url_env
        self.api_key_env = api_key_env
        self.provider_name_env = provider_name_env
        self.default_provider_label = default_provider_label
        self.availability_path = availability_path
        self.search_path = search_path
        self.quote_path = quote_path
        self.execute_path = execute_path
        self.timeout_seconds = timeout_seconds

    @property
    def base_url(self) -> str:
        return (os.getenv(self.url_env) or "").strip().rstrip("/")

    @property
    def api_key(self) -> str:
        return (os.getenv(self.api_key_env) or "").strip()

    @property
    def provider_name(self) -> str:
        return (os.getenv(self.provider_name_env) or self.default_provider_label).strip()

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def get_descriptor(self) -> IntegrationDescriptor:
        configured: List[str] = []
        missing: List[str] = []
        if self.base_url:
            configured.append(self.url_env)
        else:
            missing.append(self.url_env)
        if self.api_key:
            configured.append(self.api_key_env)
        else:
            missing.append(self.api_key_env)

        if not self.base_url:
            return IntegrationDescriptor(
                service_key=self.service_key,
                display_name=self.display_name,
                provider_name=self.provider_name,
                status=IntegrationConnectionStatus.NOT_CONNECTED,
                configured_env_vars=configured,
                missing_env_vars=missing,
                detail=(
                    f"NOT CONNECTED — set {self.url_env} (and {self.api_key_env} if required) "
                    "in backend/.env to connect an authorized external provider."
                ),
            )

        return IntegrationDescriptor(
            service_key=self.service_key,
            display_name=self.display_name,
            provider_name=self.provider_name,
            status=IntegrationConnectionStatus.CONNECTED,
            configured_env_vars=configured,
            missing_env_vars=missing,
            detail=f"Configured external endpoint ({self.provider_name}). Live verification occurs on call.",
        )

    def check_availability(self, payload: Dict[str, Any]) -> AvailabilityResult:
        if not self.base_url:
            return AvailabilityResult(
                status=IntegrationConnectionStatus.NOT_CONNECTED,
                available=False,
                options=[],
                message=(
                    f"{self.display_name} provider is NOT CONNECTED. "
                    f"Real availability cannot be retrieved until {self.url_env} is configured."
                ),
            )

        url = f"{self.base_url}{self.availability_path}"
        try:
            resp = httpx.post(url, json=payload, headers=self._headers(), timeout=self.timeout_seconds)
            if resp.status_code >= 400:
                return AvailabilityResult(
                    status=IntegrationConnectionStatus.ERROR,
                    available=False,
                    message=f"{self.provider_name} returned HTTP {resp.status_code} while checking availability.",
                    raw_error=resp.text[:300],
                )
            data = resp.json() if resp.content else {}
            options = data.get("options") if isinstance(data, dict) else []
            if not isinstance(options, list):
                options = []
            return AvailabilityResult(
                status=IntegrationConnectionStatus.CONNECTED,
                available=bool(data.get("available", len(options) > 0)) if isinstance(data, dict) else False,
                options=options,
                message=str(data.get("message") or f"Retrieved {len(options)} option(s) from {self.provider_name}."),
            )
        except Exception as exc:
            return AvailabilityResult(
                status=IntegrationConnectionStatus.ERROR,
                available=False,
                message=f"Could not reach {self.provider_name} to check availability.",
                raw_error=str(exc)[:300],
            )

    def search(self, payload: Dict[str, Any]) -> SearchResult:
        if not self.base_url:
            return SearchResult(
                status=IntegrationConnectionStatus.NOT_CONNECTED,
                provider_name=self.provider_name,
                results=[],
                message=(
                    f"{self.display_name} is NOT CONNECTED. Cannot retrieve genuine restaurants, "
                    f"products, prices, or availability until {self.url_env} is configured in backend/.env."
                ),
            )
        url = f"{self.base_url}{self.search_path}"
        try:
            resp = httpx.post(url, json=payload, headers=self._headers(), timeout=self.timeout_seconds)
            if resp.status_code >= 400:
                return SearchResult(
                    status=IntegrationConnectionStatus.ERROR,
                    provider_name=self.provider_name,
                    results=[],
                    message=f"{self.provider_name} returned HTTP {resp.status_code} during search.",
                    raw_error=resp.text[:300],
                )
            data = resp.json() if resp.content else {}
            items = data.get("results") if isinstance(data, dict) else []
            if not isinstance(items, list):
                items = []
            return SearchResult(
                status=IntegrationConnectionStatus.CONNECTED,
                provider_name=self.provider_name,
                results=items,
                message=str(
                    (data.get("message") if isinstance(data, dict) else None)
                    or f"Found {len(items)} real option(s) from {self.provider_name}."
                ),
            )
        except Exception as exc:
            return SearchResult(
                status=IntegrationConnectionStatus.ERROR,
                provider_name=self.provider_name,
                results=[],
                message=f"Could not reach {self.provider_name} to search options.",
                raw_error=str(exc)[:300],
            )

    def quote(self, payload: Dict[str, Any]) -> QuoteResult:
        if not self.base_url:
            return QuoteResult(
                status=IntegrationConnectionStatus.NOT_CONNECTED,
                provider_name=self.provider_name,
                message=(
                    f"{self.display_name} is NOT CONNECTED. Genuine pricing, delivery fees, and taxes "
                    f"cannot be calculated until {self.url_env} is configured."
                ),
            )
        url = f"{self.base_url}{self.quote_path}"
        try:
            resp = httpx.post(url, json=payload, headers=self._headers(), timeout=self.timeout_seconds)
            if resp.status_code >= 400:
                return QuoteResult(
                    status=IntegrationConnectionStatus.ERROR,
                    provider_name=self.provider_name,
                    message=f"{self.provider_name} returned HTTP {resp.status_code} while calculating quote.",
                    raw_error=resp.text[:300],
                )
            data = resp.json() if resp.content else {}
            return QuoteResult(
                status=IntegrationConnectionStatus.CONNECTED,
                provider_name=self.provider_name,
                items=list(data.get("items") or []) if isinstance(data, dict) else [],
                subtotal=float(data["subtotal"]) if isinstance(data, dict) and data.get("subtotal") is not None else None,
                delivery_fee=float(data["delivery_fee"]) if isinstance(data, dict) and data.get("delivery_fee") is not None else None,
                taxes=float(data["taxes"]) if isinstance(data, dict) and data.get("taxes") is not None else None,
                total_amount=float(data["total_amount"]) if isinstance(data, dict) and data.get("total_amount") is not None else None,
                currency=str(data.get("currency") or "INR") if isinstance(data, dict) else "INR",
                message=str(
                    (data.get("message") if isinstance(data, dict) else None)
                    or f"Pricing quote received from {self.provider_name}."
                ),
            )
        except Exception as exc:
            return QuoteResult(
                status=IntegrationConnectionStatus.ERROR,
                provider_name=self.provider_name,
                message=f"Could not reach {self.provider_name} to retrieve pricing quote.",
                raw_error=str(exc)[:300],
            )

    def execute(self, request_id: str, payload: Dict[str, Any]) -> ExternalExecutionResult:
        if not self.base_url:
            return ExternalExecutionResult(
                success=False,
                integration_status=IntegrationConnectionStatus.NOT_CONNECTED,
                provider_name=self.provider_name,
                verified=False,
                is_external_action=False,
                external_reference_id=None,
                message=(
                    f"{self.display_name} is NOT CONNECTED. No real external action was executed "
                    f"and no external confirmation ID was created. Configure {self.url_env} in backend/.env "
                    "to connect an authorized provider."
                ),
                details=dict(payload),
            )

        url = f"{self.base_url}{self.execute_path}"
        headers = self._headers()
        headers["X-Idempotency-Key"] = request_id
        try:
            resp = httpx.post(
                url,
                json={"request_id": request_id, **payload},
                headers=headers,
                timeout=self.timeout_seconds,
            )
            if resp.status_code >= 400:
                return ExternalExecutionResult(
                    success=False,
                    integration_status=IntegrationConnectionStatus.ERROR,
                    provider_name=self.provider_name,
                    verified=False,
                    is_external_action=True,
                    message=f"{self.provider_name} rejected the request (HTTP {resp.status_code}).",
                    raw_error=resp.text[:400],
                )
            data = resp.json() if resp.content else {}
            ref_id: Optional[str] = None
            if isinstance(data, dict):
                ref_id = (
                    data.get("reference_id")
                    or data.get("confirmation_id")
                    or data.get("booking_id")
                    or data.get("ticket_id")
                    or data.get("pnr")
                )
                if ref_id is not None:
                    ref_id = str(ref_id)
            verified = bool(ref_id)
            return ExternalExecutionResult(
                success=verified or bool(data.get("success", False) if isinstance(data, dict) else False),
                integration_status=IntegrationConnectionStatus.CONNECTED,
                provider_name=self.provider_name,
                verified=verified,
                is_external_action=True,
                external_reference_id=ref_id,
                message=str(
                    (data.get("message") if isinstance(data, dict) else None)
                    or (
                        f"Confirmed by {self.provider_name} (Reference ID: {ref_id})."
                        if ref_id
                        else f"Response received from {self.provider_name}, but no confirmation ID was returned."
                    )
                ),
                details=data if isinstance(data, dict) else {},
            )
        except Exception as exc:
            return ExternalExecutionResult(
                success=False,
                integration_status=IntegrationConnectionStatus.ERROR,
                provider_name=self.provider_name,
                verified=False,
                is_external_action=True,
                message=f"Failed to reach {self.provider_name}. No action was verified.",
                raw_error=str(exc)[:300],
            )
