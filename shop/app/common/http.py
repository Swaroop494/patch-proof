import asyncio

import httpx

from app.common.errors import ShopError, Unavailable
from app.common.telemetry import propagator, span


class ServiceClient:
    """Calls another service of the shop, as the shop itself."""

    def __init__(
        self, name: str, base_url: str, secret: str, timeout_s: float, transport: httpx.AsyncBaseTransport | None
    ) -> None:
        self._name = name
        self._timeout_s = timeout_s
        self._client = httpx.AsyncClient(
            base_url=base_url, headers={"X-Service-Secret": secret}, timeout=timeout_s, transport=transport
        )

    async def get(self, path: str, params: dict | None = None):
        return await self._request("GET", path, params=params)

    async def post(self, path: str, json: dict | None = None):
        return await self._request("POST", path, json=json)

    async def _request(self, method: str, path: str, **options):
        with span(f"{method} {self._name}{path}", **{"peer.service": self._name}):
            headers: dict[str, str] = {}
            propagator.inject(headers)
            try:
                # httpx limits each read; the whole call needs a deadline too.
                async with asyncio.timeout(self._timeout_s):
                    response = await self._client.request(method, path, headers=headers, **options)
            except (httpx.TransportError, TimeoutError) as error:
                raise Unavailable(self._name) from error
        if response.status_code >= 500:
            raise Unavailable(self._name)
        if response.status_code >= 400:
            raise ShopError(response.status_code, response.json()["detail"])
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
