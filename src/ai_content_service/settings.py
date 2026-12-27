from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="AI_CONTENT_",
        extra="ignore",
    )

    app_name: str = "AI.ContentService"
    document_backend: Literal["memory", "cosmos"] = "memory"
    storage_backend: Literal["local", "azure"] = "local"

    cosmos_endpoint: str | None = None
    cosmos_database_name: str | None = None
    cosmos_main_container_name: str | None = None
    cosmos_catalog_container_name: str | None = None

    storage_account_name: str | None = None
    blob_container_name: str = "content"
    front_door_storage_endpoint: str | None = None
    local_content_path: Path = Path("data/content")

    allow_anonymous: bool = False
    anonymous_user_id: str = "00000000-0000-0000-0000-000000000000"
    user_header: str = "X-User-Id"

    ms_learn_catalog_url: str = "https://learn.microsoft.com/api/catalog/"
    github_api_url: str = "https://api.github.com"
    github_token: str | None = None

    @model_validator(mode="after")
    def validate_backends(self) -> "Settings":
        if self.document_backend == "cosmos":
            required = {
                "cosmos_endpoint": self.cosmos_endpoint,
                "cosmos_database_name": self.cosmos_database_name,
                "cosmos_main_container_name": self.cosmos_main_container_name,
                "cosmos_catalog_container_name": self.cosmos_catalog_container_name,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError(
                    "Cosmos backend requires: " + ", ".join(sorted(missing))
                )

        if self.storage_backend == "azure" and not self.storage_account_name:
            raise ValueError(
                "Azure storage backend requires storage_account_name"
            )

        return self

