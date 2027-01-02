import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    token_secret: str
    service_secret: str
    webhook_secret: str
    catalog_url: str = "http://catalog:8000"
    inventory_url: str = "http://inventory:8000"
    payments_url: str = "http://payments:8000"
    provider_url: str = "http://provider:8000"
    otlp_endpoint: str | None = None
    db_pool_size: int = 10
    db_acquire_timeout_s: float = 3.0
    service_timeout_s: float = 10.0
    provider_timeout_s: float = 2.0
    provider_attempts: int = 3
    provider_backoff_s: float = 0.2
    webhook_interval_s: float = 0.0
    tax_basis_points: int = 825
    reservation_ttl_s: int = 900

    @classmethod
    def from_env(cls) -> "Settings":
        """Secrets have no default on purpose: a service without them must not start."""
        env = os.environ
        return cls(
            database_url=env["DATABASE_URL"],
            redis_url=env["REDIS_URL"],
            token_secret=env["TOKEN_SECRET"],
            service_secret=env["SERVICE_SECRET"],
            webhook_secret=env["WEBHOOK_SECRET"],
            catalog_url=env.get("CATALOG_URL", cls.catalog_url),
            inventory_url=env.get("INVENTORY_URL", cls.inventory_url),
            payments_url=env.get("PAYMENTS_URL", cls.payments_url),
            provider_url=env.get("PROVIDER_URL", cls.provider_url),
            otlp_endpoint=env.get("OTEL_EXPORTER_OTLP_ENDPOINT"),
            db_pool_size=int(env.get("DB_POOL_SIZE", cls.db_pool_size)),
            db_acquire_timeout_s=float(env.get("DB_ACQUIRE_TIMEOUT_S", cls.db_acquire_timeout_s)),
            provider_timeout_s=float(env.get("PROVIDER_TIMEOUT_S", cls.provider_timeout_s)),
            webhook_interval_s=float(env.get("WEBHOOK_INTERVAL_S", cls.webhook_interval_s)),
        )
