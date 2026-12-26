import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


@lru_cache(maxsize=32)
def _parse_proxy_networks(raw: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    items = [part.strip() for part in raw.split(",") if part.strip()]
    return tuple(ipaddress.ip_network(item, strict=False) for item in items)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KB_", env_file=".env", extra="ignore")
    environment: Literal["development", "test", "production", "restore"] = "development"
    component: Literal["service", "worker"] = "service"
    database_url: str = "postgresql+psycopg://knowledgecenter@localhost/knowledgecenter"
    vault_database_url: str = ""
    database_url_file: Path | None = None
    vault_database_url_file: Path | None = None
    public_base_url: str = "http://127.0.0.1:8000"
    data_root: Path = Path(".local/runtime")
    source_root: Path = Path(".local/runtime/source")
    backup_root: Path = Path(".local/runtime/backups")
    nas_backup_configured: bool = False
    vault_machine_key_file: Path = Path(".local/runtime/vault-machine.json")
    worker_token_file: Path = Path(".local/runtime/worker-token")
    model_url: str = "http://kb-models:8000"
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key_file: Path | None = None
    embedding_model: str = "BAAI/bge-m3"
    embedding_revision: str = ""
    collection: str = "kb_chunks_bgem3_v1"
    web_root: Path = Path("web/dist")
    storage_mode: Literal["local-pilot", "nas"] = "local-pilot"
    source_storage_id: str = ""
    upload_max_bytes: int = 50 * 1024 * 1024
    session_hours: int = 12
    lease_seconds: int = 300
    scheduler_enabled: bool = True
    # Explicit local-only exercise of sandbox quotas. Production never consumes sandbox grants.
    billing_sandbox_entitlements: bool = False
    trusted_proxy_cidrs: str = ""
    sentry_dsn: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    sentry_release: str = ""
    import_min_host_memory_gib: int = 10
    import_min_disk_free_gib: int = 40

    @model_validator(mode="after")
    def private_configuration(self):
        _parse_proxy_networks(self.trusted_proxy_cidrs)
        if self.storage_mode == "nas" and not re.fullmatch(r"[a-f0-9-]{36}", self.source_storage_id):
            raise ValueError("NAS mode requires its configured source storage identity")
        if self.database_url_file:
            self.database_url = self.database_url_file.read_text().strip()
        if self.vault_database_url_file:
            self.vault_database_url = self.vault_database_url_file.read_text().strip()
        if self.environment == "production":
            if not re.fullmatch(r"[a-f0-9]{40}", self.embedding_revision):
                raise ValueError("Production requires a pinned embedding revision")
            if urlsplit(self.public_base_url).scheme != "https" or not self.source_root.is_absolute():
                raise ValueError("Production requires HTTPS and an absolute source path")
            if self.component == "service" and (
                not self.database_url_file or not self.vault_database_url_file
            ):
                raise ValueError("Production service requires dedicated database credential files")
        return self

    @property
    def secure_cookies(self) -> bool:
        return self.public_base_url.startswith("https://")

    @property
    def trusted_proxy_networks(self) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
        return _parse_proxy_networks(self.trusted_proxy_cidrs)


@lru_cache
def settings() -> Settings:
    return Settings()
