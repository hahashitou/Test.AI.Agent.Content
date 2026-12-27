import asyncio
import mimetypes
from collections.abc import AsyncIterator
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from azure.core.credentials_async import AsyncTokenCredential
from azure.cosmos.aio import CosmosClient
from azure.identity.aio import DefaultAzureCredential
from azure.storage.blob.aio import BlobServiceClient

from .settings import Settings


class DocumentStore(Protocol):
    async def get(self, document_id: str) -> dict[str, Any] | None: ...

    async def find(
        self,
        document_type: str,
        *,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]: ...

    async def create(self, document: dict[str, Any]) -> dict[str, Any]: ...

    async def replace(self, document: dict[str, Any]) -> dict[str, Any]: ...

    async def delete(self, document: dict[str, Any]) -> None: ...


class MemoryDocumentStore:
    def __init__(self) -> None:
        self._documents: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def get(self, document_id: str) -> dict[str, Any] | None:
        document = self._documents.get(document_id)
        return deepcopy(document) if document and not document.get("deleted") else None

    async def find(
        self,
        document_type: str,
        *,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        filters = filters or {}
        results = []
        for document in self._documents.values():
            if document.get("deleted") or document.get("type") != document_type:
                continue
            data = document.get("data", {})
            if all(data.get(key) == value for key, value in filters.items()):
                results.append(deepcopy(document))
        return results

    async def create(self, document: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            document_id = document["id"]
            if document_id in self._documents:
                raise ValueError(f"Document '{document_id}' already exists")
            self._documents[document_id] = deepcopy(document)
        return deepcopy(document)

    async def replace(self, document: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            document_id = document["id"]
            if document_id not in self._documents:
                raise KeyError(document_id)
            self._documents[document_id] = deepcopy(document)
        return deepcopy(document)

    async def delete(self, document: dict[str, Any]) -> None:
        async with self._lock:
            self._documents.pop(document["id"], None)


class CosmosDocumentStore:
    def __init__(self, client: CosmosClient, database: str, container: str) -> None:
        self._container = client.get_database_client(database).get_container_client(
            container
        )

    async def get(self, document_id: str) -> dict[str, Any] | None:
        query = "SELECT TOP 1 * FROM c WHERE c.id = @id AND c.deleted = false"
        results = self._container.query_items(
            query=query,
            parameters=[{"name": "@id", "value": document_id}],
        )
        async for document in results:
            return document
        return None

    async def find(
        self,
        document_type: str,
        *,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["c.type = @type", "c.deleted = false"]
        parameters = [{"name": "@type", "value": document_type}]
        for index, (key, value) in enumerate((filters or {}).items()):
            parameter = f"@filter{index}"
            clauses.append(f"c.data.{key} = {parameter}")
            parameters.append({"name": parameter, "value": value})
        query = "SELECT * FROM c WHERE " + " AND ".join(clauses)
        return [
            item
            async for item in self._container.query_items(
                query=query,
                parameters=parameters,
            )
        ]

    async def create(self, document: dict[str, Any]) -> dict[str, Any]:
        return await self._container.create_item(document)

    async def replace(self, document: dict[str, Any]) -> dict[str, Any]:
        return await self._container.replace_item(document["id"], document)

    async def delete(self, document: dict[str, Any]) -> None:
        await self._container.delete_item(document["id"], document["partition"])


@dataclass(slots=True)
class StoredContent:
    name: str
    content_type: str
    data: bytes


class ContentStorage(Protocol):
    async def list_names(self, prefix: str) -> list[str]: ...

    async def read(self, name: str) -> StoredContent | None: ...

    async def public_url(self, name: str) -> str | None: ...


class LocalContentStorage:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _resolve(self, name: str) -> Path:
        path = (self._root / name).resolve()
        if path != self._root and self._root not in path.parents:
            raise ValueError("Blob name escapes the configured content directory")
        return path

    async def list_names(self, prefix: str) -> list[str]:
        root = self._resolve(prefix)
        if not root.exists():
            return []
        return [
            path.relative_to(self._root).as_posix()
            for path in root.rglob("*")
            if path.is_file()
        ]

    async def read(self, name: str) -> StoredContent | None:
        path = self._resolve(name)
        if not path.is_file():
            return None
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return StoredContent(path.name, content_type, await asyncio.to_thread(path.read_bytes))

    async def public_url(self, name: str) -> str | None:
        return None


class AzureContentStorage:
    def __init__(
        self,
        blob_service: BlobServiceClient,
        credential: AsyncTokenCredential,
        settings: Settings,
    ) -> None:
        self._service = blob_service
        self._credential = credential
        self._container = blob_service.get_container_client(
            settings.blob_container_name
        )
        self._account_name = settings.storage_account_name or ""
        self._container_name = settings.blob_container_name
        self._front_door = (
            settings.front_door_storage_endpoint.rstrip("/")
            if settings.front_door_storage_endpoint
            else None
        )

    async def list_names(self, prefix: str) -> list[str]:
        return [
            item.name
            async for item in self._container.list_blobs(name_starts_with=prefix)
        ]

    async def read(self, name: str) -> StoredContent | None:
        blob = self._container.get_blob_client(name)
        if not await blob.exists():
            return None
        properties = await blob.get_blob_properties()
        data = await (await blob.download_blob()).readall()
        content_type = (
            properties.content_settings.content_type or "application/octet-stream"
        )
        return StoredContent(Path(name).name, content_type, data)

    async def public_url(self, name: str) -> str | None:
        if not self._front_door:
            return None
        from datetime import datetime, timedelta, timezone
        from urllib.parse import quote

        from azure.storage.blob import BlobSasPermissions, generate_blob_sas

        now = datetime.now(timezone.utc)
        delegation_key = await self._service.get_user_delegation_key(
            key_start_time=now,
            key_expiry_time=now + timedelta(days=1),
        )
        token = generate_blob_sas(
            account_name=self._account_name,
            container_name=self._container_name,
            blob_name=name,
            user_delegation_key=delegation_key,
            permission=BlobSasPermissions(read=True),
            start=now,
            expiry=now + timedelta(days=1),
        )
        return (
            f"{self._front_door}/{self._container_name}/"
            f"{quote(name, safe='/')}?{token}"
        )


@dataclass(slots=True)
class StoreResources:
    main: DocumentStore
    catalog: DocumentStore
    content: ContentStorage
    credential: DefaultAzureCredential | None = None
    cosmos_client: CosmosClient | None = None
    blob_service: BlobServiceClient | None = None

    async def close(self) -> None:
        if self.cosmos_client:
            await self.cosmos_client.close()
        if self.blob_service:
            await self.blob_service.close()
        if self.credential:
            await self.credential.close()


def build_store_resources(settings: Settings) -> StoreResources:
    credential: DefaultAzureCredential | None = None
    cosmos_client: CosmosClient | None = None
    blob_service: BlobServiceClient | None = None

    if settings.document_backend == "cosmos":
        credential = DefaultAzureCredential()
        cosmos_client = CosmosClient(settings.cosmos_endpoint, credential=credential)
        main: DocumentStore = CosmosDocumentStore(
            cosmos_client,
            settings.cosmos_database_name or "",
            settings.cosmos_main_container_name or "",
        )
        catalog: DocumentStore = CosmosDocumentStore(
            cosmos_client,
            settings.cosmos_database_name or "",
            settings.cosmos_catalog_container_name or "",
        )
    else:
        main = MemoryDocumentStore()
        catalog = MemoryDocumentStore()

    if settings.storage_backend == "azure":
        credential = credential or DefaultAzureCredential()
        blob_service = BlobServiceClient(
            account_url=(
                f"https://{settings.storage_account_name}.blob.core.windows.net"
            ),
            credential=credential,
        )
        content: ContentStorage = AzureContentStorage(
            blob_service,
            credential,
            settings,
        )
    else:
        content = LocalContentStorage(settings.local_content_path)

    return StoreResources(
        main=main,
        catalog=catalog,
        content=content,
        credential=credential,
        cosmos_client=cosmos_client,
        blob_service=blob_service,
    )

