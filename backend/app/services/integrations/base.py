"""Abstract interfaces for real external service integrations.

CRITICAL HONESTY RULE:
Adapters must NEVER fabricate availability, booking confirmation IDs, PNRs,
or real-world execution success when an external API is unconfigured or fails.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class IntegrationConnectionStatus(str, Enum):
    CONNECTED = "CONNECTED"
    NOT_CONNECTED = "NOT_CONNECTED"
    ERROR = "ERROR"


@dataclass
class IntegrationDescriptor:
    service_key: str
    display_name: str
    provider_name: str
    status: IntegrationConnectionStatus
    configured_env_vars: List[str] = field(default_factory=list)
    missing_env_vars: List[str] = field(default_factory=list)
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "service_key": self.service_key,
            "display_name": self.display_name,
            "provider_name": self.provider_name,
            "status": self.status.value,
            "configured_env_vars": self.configured_env_vars,
            "missing_env_vars": self.missing_env_vars,
            "detail": self.detail,
        }


@dataclass
class AvailabilityResult:
    status: IntegrationConnectionStatus
    available: bool
    options: List[Dict[str, Any]] = field(default_factory=list)
    message: str = ""
    raw_error: Optional[str] = None


@dataclass
class SearchResult:
    status: IntegrationConnectionStatus
    provider_name: str
    results: List[Dict[str, Any]] = field(default_factory=list)
    message: str = ""
    raw_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "provider_name": self.provider_name,
            "results": self.results,
            "message": self.message,
            "raw_error": self.raw_error,
        }


@dataclass
class QuoteResult:
    status: IntegrationConnectionStatus
    provider_name: str
    items: List[Dict[str, Any]] = field(default_factory=list)
    subtotal: Optional[float] = None
    delivery_fee: Optional[float] = None
    taxes: Optional[float] = None
    total_amount: Optional[float] = None
    currency: str = "INR"
    message: str = ""
    raw_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "provider_name": self.provider_name,
            "items": self.items,
            "subtotal": self.subtotal,
            "delivery_fee": self.delivery_fee,
            "taxes": self.taxes,
            "total_amount": self.total_amount,
            "currency": self.currency,
            "message": self.message,
            "raw_error": self.raw_error,
        }


@dataclass
class ExternalExecutionResult:
    success: bool
    integration_status: IntegrationConnectionStatus
    provider_name: str
    verified: bool = False
    is_external_action: bool = False
    external_reference_id: Optional[str] = None
    message: str = ""
    details: Dict[str, Any] = field(default_factory=dict)
    raw_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "integration_status": self.integration_status.value,
            "provider_name": self.provider_name,
            "verified": self.verified,
            "is_external_action": self.is_external_action,
            "external_reference_id": self.external_reference_id,
            "message": self.message,
            "details": self.details,
            "raw_error": self.raw_error,
        }


class ExternalServiceAdapter(ABC):
    """Base contract for authorized external service REST integrations."""

    service_key: str
    display_name: str

    @abstractmethod
    def get_descriptor(self) -> IntegrationDescriptor:
        """Report honest connection status without making fake calls."""

    @abstractmethod
    def check_availability(self, payload: Dict[str, Any]) -> AvailabilityResult:
        """Retrieve real availability from the connected external provider."""

    def search(self, payload: Dict[str, Any]) -> SearchResult:
        """Search real restaurants, grocery items, or shopping products (never fabricated)."""
        return SearchResult(
            status=IntegrationConnectionStatus.NOT_CONNECTED,
            provider_name=self.display_name,
            results=[],
            message=f"{self.display_name} search is not implemented or provider is NOT CONNECTED.",
        )

    def quote(self, payload: Dict[str, Any]) -> QuoteResult:
        """Retrieve genuine itemized quote/bill (prices, delivery charge, taxes) from provider."""
        return QuoteResult(
            status=IntegrationConnectionStatus.NOT_CONNECTED,
            provider_name=self.display_name,
            message=f"{self.display_name} pricing quote is unavailable because provider is NOT CONNECTED.",
        )

    @abstractmethod
    def execute(self, request_id: str, payload: Dict[str, Any]) -> ExternalExecutionResult:
        """Execute an authorized external request and return real provider verification."""
