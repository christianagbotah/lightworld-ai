"""Payment provider abstraction with a Hubtel sandbox interface.

DIRECTIVE 005 Task 5. The platform NEVER talks to a real payment network by
default:

  * ``OfflineSandboxProvider`` (default): simulates checkout completion in
    the sandbox ledger - a payment intent is recorded, marked clearly as
    ``sandbox`` and offline, and subscriptions activate against it. No
    network call, no credentials, no real money.
  * ``HubtelSandboxProvider``: the genuine interface to Hubtel's SANDBOX
    receive-money API (https://sandbox.paybox.hubtel.com). Only built when
    the sandbox credentials are fully configured AND explicitly enabled;
    without them every checkout is refused rather than silently falling back
    to something else (fail-closed discipline).
  * ``PaymentProvider``: the interface both implement, so billing logic
    never imports a concrete provider directly.

Webhook verification is HMAC-based and mandatory for any real (non-sandbox)
activation decision; no subscription upgrade may ever trust an unverified
callback.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class CheckoutResult:
    """Outcome of a checkout initiation (sandbox or provider-backed)."""

    reference: str
    redirect_url: str
    sandbox: bool
    provider: str


@dataclass(frozen=True)
class WebhookVerification:
    valid: bool
    reason: str


class PaymentProvider(ABC):
    name: str = "abstract"

    @abstractmethod
    def create_checkout(
        self, *, amount_ghs: float, plan_code: str, customer_email: str
    ) -> CheckoutResult:
        """Start a checkout for one plan month at the given amount."""

    def verify_webhook(
        self, *, raw_body: bytes, signature: str
    ) -> WebhookVerification:
        """Verify a payment webhook callback signature."""
        return WebhookVerification(
            valid=False,
            reason=f"provider {self.name} does not implement webhook verification",
        )


class OfflineSandboxProvider(PaymentProvider):
    """Fully local sandbox: no network, no credentials, no real money.

    Checkout references are deterministic-random UUIDs recorded by the
    caller (sandbox ledger); activation against an offline-sandbox intent is
    ALWAYS labelled sandbox and never presented as a real payment.
    """

    name = "offline-sandbox"

    def create_checkout(
        self, *, amount_ghs: float, plan_code: str, customer_email: str
    ) -> CheckoutResult:
        reference = f"sbx-{uuid.uuid4().hex[:24]}"
        return CheckoutResult(
            reference=reference,
            redirect_url=f"local://sandbox-checkout/{reference}",
            sandbox=True,
            provider=self.name,
        )

    def verify_webhook(
        self, *, raw_body: bytes, signature: str
    ) -> WebhookVerification:
        return WebhookVerification(
            valid=False,
            reason=(
                "offline sandbox provider never receives webhooks; "
                "sandbox activations are recorded locally only"
            ),
        )


class HubtelSandboxProvider(PaymentProvider):
    """Genuine Hubtel sandbox interface (opt-in, credentials required).

    Constructed only through :func:`build_payment_provider` after the
    settings gates pass: full sandbox credentials plus the explicit
    ``hubtel_sandbox_enabled`` flag. The HTTP call itself targets Hubtel's
    documented sandbox endpoint
    ``https://sandbox.paybox.hubtel.com/api/v1/checkout/initiate`` with basic
    authentication; nothing is activated in production and no real money can
    move (Hubtel sandbox tokens are not real credentials).
    """

    name = "hubtel-sandbox"
    SANDBOX_BASE = "https://sandbox.paybox.hubtel.com"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        callback_url: str = "",
        timeout: float = 30.0,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._callback_url = callback_url
        self._timeout = timeout

    def create_checkout(
        self, *, amount_ghs: float, plan_code: str, customer_email: str
    ) -> CheckoutResult:
        import httpx

        payload = {
            "description": f"Lightworld AI {plan_code} plan (sandbox)",
            "callbackUrl": self._callback_url or "https://localhost/callback",
            "targetOrPayeeInfo": {
                "msisdn": "0240000000",
                "merchantName": "Lightworld AI",
                "amount": round(amount_ghs, 2),
            },
            "customerInfo": {
                "name": customer_email,
                "email": customer_email,
            },
        }
        response = httpx.post(
            f"{self.SANDBOX_BASE}/api/v1/checkout/initiate",
            json=payload,
            auth=(self._client_id, self._client_secret),
            timeout=self._timeout,
        )
        response.raise_for_status()
        data = response.json()
        token = str(data.get("token") or data.get("checkoutToken") or "")
        if not token:
            raise ValueError("hubtel sandbox returned no checkout token")
        return CheckoutResult(
            reference=token,
            redirect_url=f"{self.SANDBOX_BASE}/web-checkout/{token}",
            sandbox=True,
            provider=self.name,
        )

    def verify_webhook(
        self, *, raw_body: bytes, signature: str
    ) -> WebhookVerification:
        if not self._client_secret:
            return WebhookVerification(valid=False, reason="no secret configured")
        digest = hmac.new(
            self._client_secret.encode(), raw_body, hashlib.sha256
        ).hexdigest()
        if hmac.compare_digest(digest, signature or ""):
            return WebhookVerification(valid=True, reason="")
        return WebhookVerification(
            valid=False, reason="HMAC signature mismatch"
        )


def build_payment_provider(settings) -> PaymentProvider:  # type: ignore[no-untyped-def]
    """Fail-closed payment provider construction.

    Default and only always-available provider: the offline sandbox. The
    Hubtel SANDBOX provider requires complete credentials plus the explicit
    enable flag; anything partially configured is refused.
    """
    provider = getattr(settings, "payment_provider", "offline-sandbox")
    if provider == "offline-sandbox":
        return OfflineSandboxProvider()
    if provider == "hubtel-sandbox":
        client_id = getattr(settings, "hubtel_sandbox_client_id", None) or ""
        client_secret = getattr(settings, "hubtel_sandbox_client_secret", None) or ""
        enabled = bool(getattr(settings, "hubtel_sandbox_enabled", False))
        if not enabled:
            raise ValueError(
                "payment_provider=hubtel-sandbox is disabled until "
                "LIGHTWORLD_HUBTEL_SANDBOX_ENABLED=true is set by an operator "
                "with sandbox credentials"
            )
        if not client_id or not client_secret:
            raise ValueError(
                "payment_provider=hubtel-sandbox requires "
                "hubtel_sandbox_client_id and hubtel_sandbox_client_secret"
            )
        callback = getattr(settings, "hubtel_sandbox_callback_url", None) or ""
        return HubtelSandboxProvider(
            client_id, client_secret, callback_url=callback
        )
    raise ValueError(f"unknown payment provider: {provider}")


def webhook_signature(secret: str, raw_body: bytes) -> str:
    """Compute the expected HMAC-SHA256 webhook signature (test/helper)."""
    return hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()


def _stable_json(payload: dict) -> bytes:  # pragma: no cover - helper
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
