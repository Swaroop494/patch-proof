import asyncio
import logging

import httpx

from app.common.errors import Unavailable
from app.common.settings import Settings
from app.common.telemetry import span

log = logging.getLogger("shop.payments.provider")


class ProviderClient:
    """The external payment provider: slow or broken at times, so every call is bounded and repeatable."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None) -> None:
        self._timeout_s = settings.provider_timeout_s
        self._attempts = settings.provider_attempts
        self._backoff_s = settings.provider_backoff_s
        self._client = httpx.AsyncClient(
            base_url=settings.provider_url, timeout=settings.provider_timeout_s, transport=transport
        )

    async def charge(self, key: str, reference: str, amount_cents: int, card_token: str) -> bool:
        """Whether the card was accepted. The same key never charges twice."""
        response = await self._call(
            "POST", "/charges", key, {"reference": reference, "amount_cents": amount_cents, "card_token": card_token}
        )
        return response.status_code == 201

    async def find_charge(self, key: str) -> bool | None:
        """How a charge ended, for when its answer was lost: accepted, declined, or None if it never arrived."""
        response = await self._call("GET", f"/charges/{key}", key)
        return response.json()["status"] == "captured" if response.status_code == 200 else None

    async def refund(self, key: str, charge_key: str, amount_cents: int) -> bool:
        response = await self._call("POST", "/refunds", key, {"charge_key": charge_key, "amount_cents": amount_cents})
        return response.status_code == 201

    async def _call(self, method: str, path: str, key: str, body: dict | None = None) -> httpx.Response:
        """Any answer below 500 is final. Everything else is tried again, with the same key, a few times."""
        for attempt in range(1, self._attempts + 1):
            try:
                with span(f"{method} provider{path}", attempt=attempt, **{"peer.service": "provider"}):
                    async with asyncio.timeout(self._timeout_s):
                        response = await self._client.request(
                            method, path, json=body, headers={"Idempotency-Key": key}
                        )
                if response.status_code < 500:
                    return response
                reason = f"status {response.status_code}"
            except (httpx.TransportError, TimeoutError) as error:
                reason = type(error).__name__
            log.warning("provider_call_failed", extra={"path": path, "attempt": attempt, "reason": reason})
            if attempt < self._attempts:
                await asyncio.sleep(self._backoff_s * 2 ** (attempt - 1))
        raise Unavailable("payment provider")

    async def close(self) -> None:
        await self._client.aclose()
