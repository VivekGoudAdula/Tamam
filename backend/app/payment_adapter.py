"""Provider-neutral payment adapter interface and Cashfree Payment Links implementation."""

from abc import ABC, abstractmethod
import base64
from collections.abc import Mapping
from datetime import datetime
import hashlib
import hmac
import time
from typing import Any

from fastapi import HTTPException, status
import httpx


class PaymentAdapter(ABC):
    """Provider-neutral payment gateway interface."""

    @abstractmethod
    async def create_link(
        self,
        *,
        link_id: str,
        amount: float,
        currency: str,
        purpose: str,
        customer_name: str,
        customer_email: str,
        customer_phone: str,
        return_url: str,
        notify_url: str | None,
        expiry_time: datetime,
    ) -> dict[str, Any]:
        """Create a hosted payment link and return normalized link metadata."""

    @abstractmethod
    async def get_status(self, link_id: str) -> dict[str, Any]:
        """Fetch current link status, amount, currency, and associated order id."""

    @abstractmethod
    async def refund(
        self,
        *,
        order_id: str,
        amount: float,
        refund_id: str,
        note: str,
    ) -> dict[str, Any]:
        """Initiate a full or partial refund for a paid order."""

    @abstractmethod
    def verify_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> bool:
        """Verify webhook signature and freshness over the raw request body."""


class CashfreePaymentAdapter(PaymentAdapter):
    """Cashfree Payment Links API adapter (sandbox by default)."""

    SANDBOX_BASE_URL = "https://sandbox.cashfree.com/pg"
    PRODUCTION_BASE_URL = "https://api.cashfree.com/pg"
    MAX_WEBHOOK_AGE_SECONDS = 300

    def __init__(
        self,
        *,
        app_id: str,
        secret_key: str,
        env: str = "sandbox",
        api_version: str = "2025-01-01",
        hotel_live_enabled: bool = False,
    ) -> None:
        self._app_id = app_id.strip()
        self._secret_key = secret_key.strip()
        normalized_env = env.strip().lower()
        if normalized_env == "production":
            if not hotel_live_enabled:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Live payments are locked for this hotel.",
                )
            self._base_url = self.PRODUCTION_BASE_URL
        else:
            self._base_url = self.SANDBOX_BASE_URL
        self._api_version = api_version.strip() or "2025-01-01"

    def _ensure_credentials(self) -> None:
        if not self._app_id or not self._secret_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Online payment gateway credentials are not configured.",
            )

    def _headers(self) -> dict[str, str]:
        self._ensure_credentials()
        return {
            "Content-Type": "application/json",
            "x-api-version": self._api_version,
            "x-client-id": self._app_id,
            "x-client-secret": self._secret_key,
        }

    @staticmethod
    def _clean_phone(phone: str) -> str:
        digits = "".join(ch for ch in phone if ch.isdigit())
        if len(digits) >= 10:
            return digits[-10:]
        return "9999999999"

    async def create_link(
        self,
        *,
        link_id: str,
        amount: float,
        currency: str,
        purpose: str,
        customer_name: str,
        customer_email: str,
        customer_phone: str,
        return_url: str,
        notify_url: str | None,
        expiry_time: datetime,
    ) -> dict[str, Any]:
        """Call POST /pg/links on Cashfree."""
        link_meta: dict[str, Any] = {
            "return_url": return_url,
            "upi_intent": False,
        }
        if notify_url and notify_url.startswith("https://"):
            link_meta["notify_url"] = notify_url

        payload = {
            "link_id": link_id,
            "link_amount": round(float(amount), 2),
            "link_currency": currency.upper(),
            "link_purpose": purpose[:100],
            "customer_details": {
                "customer_name": customer_name[:80],
                "customer_email": customer_email[:120],
                "customer_phone": self._clean_phone(customer_phone),
            },
            "link_meta": link_meta,
            "link_expiry_time": expiry_time.isoformat(),
            "link_partial_payments": False,
            "link_auto_reminders": False,
            "link_notify": {"send_sms": False, "send_email": False},
        }

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self._base_url}/links",
                headers=self._headers(),
                json=payload,
            )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unable to create payment link with Cashfree.",
            )
        data = resp.json()
        return {
            "link_id": str(data.get("link_id") or link_id),
            "provider_ref": str(data.get("cf_link_id") or ""),
            "link_url": str(data.get("link_url") or ""),
            "link_status": str(data.get("link_status") or "ACTIVE"),
            "amount": float(data.get("link_amount") or amount),
            "currency": str(data.get("link_currency") or currency.upper()),
        }

    async def get_status(self, link_id: str) -> dict[str, Any]:
        """Call GET /pg/links/{link_id} and (if paid) GET /pg/links/{link_id}/orders."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{self._base_url}/links/{link_id}",
                headers=self._headers(),
            )
            if resp.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Unable to fetch payment status from Cashfree.",
                )
            data = resp.json()
            order_id: str | None = None
            if str(data.get("link_status") or "").upper() == "PAID":
                orders_resp = await client.get(
                    f"{self._base_url}/links/{link_id}/orders",
                    headers=self._headers(),
                )
                if orders_resp.status_code < 400:
                    orders_payload = orders_resp.json()
                    if isinstance(orders_payload, list):
                        for ord_item in orders_payload:
                            if str(ord_item.get("order_status") or "").upper() == "PAID":
                                order_id = str(ord_item.get("order_id") or "")
                                break
                        if not order_id and orders_payload:
                            order_id = str(orders_payload[0].get("order_id") or "")

        return {
            "link_id": str(data.get("link_id") or link_id),
            "provider_ref": str(data.get("cf_link_id") or ""),
            "link_status": str(data.get("link_status") or "ACTIVE").upper(),
            "amount": float(data.get("link_amount") or 0.0),
            "currency": str(data.get("link_currency") or "INR").upper(),
            "order_id": order_id,
        }

    async def refund(
        self,
        *,
        order_id: str,
        amount: float,
        refund_id: str,
        note: str,
    ) -> dict[str, Any]:
        """Call POST /pg/orders/{order_id}/refunds on Cashfree."""
        payload = {
            "refund_amount": round(float(amount), 2),
            "refund_id": refund_id[:40],
            "refund_note": note[:200],
            "refund_speed": "STANDARD",
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self._base_url}/orders/{order_id}/refunds",
                headers=self._headers(),
                json=payload,
            )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Cashfree refund request failed.",
            )
        data = resp.json()
        return {
            "refund_id": str(data.get("refund_id") or refund_id),
            "cf_refund_id": str(data.get("cf_refund_id") or ""),
            "refund_status": str(data.get("refund_status") or "PENDING").upper(),
            "refund_amount": float(data.get("refund_amount") or amount),
        }

    def verify_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> bool:
        """Verify Cashfree x-webhook-signature and x-webhook-timestamp over raw_body."""
        if not self._secret_key:
            return False
        lowered = {k.lower(): v for k, v in headers.items()}
        timestamp = (lowered.get("x-webhook-timestamp") or "").strip()
        signature = (lowered.get("x-webhook-signature") or "").strip()
        if not timestamp or not signature:
            return False
        try:
            ts_num = float(timestamp)
        except ValueError:
            return False
        # Cashfree sends milliseconds since epoch; normalize if seconds are ever sent.
        ts_sec = ts_num / 1000.0 if ts_num > 1e12 else ts_num
        if abs(time.time() - ts_sec) > self.MAX_WEBHOOK_AGE_SECONDS:
            return False

        signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
        digest = hmac.new(
            self._secret_key.encode("utf-8"),
            signed_payload,
            hashlib.sha256,
        ).digest()
        expected_sig = base64.b64encode(digest).decode("utf-8")
        return hmac.compare_digest(expected_sig, signature)
