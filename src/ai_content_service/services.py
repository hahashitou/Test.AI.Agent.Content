from __future__ import annotations

from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

from .microsoft_learn import MicrosoftLearnProcessor
from .models import (
    AudioMetadata,
    CatalogItemDto,
    CatalogLearningObjectType,
    CatalogProvider,
    CatalogSource,
    ContentResponse,
    LearnerProgressDto,
    LearnerProgressState,
    LearningObjectDto,
    LearningObjectGenerationStatus,
    LearningObjectType,
    PlayerSessionDto,
    VideoMetadata,
)
from .settings import Settings
from .stores import ContentStorage, DocumentStore, StoreResources


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def distinct(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def new_document(
    document_type: str,
    data: dict[str, Any],
    *,
    prefix: str,
    partition: str,
) -> dict[str, Any]:
    timestamp = now_iso()
    return {
        "id": f"{prefix}-{uuid4()}",
        "partition": partition,
        "type": document_type,
        "createdAt": timestamp,
        "updatedAt": timestamp,
        "deleted": False,
        "data": data,
    }


class CatalogService:
    def __init__(self, store: DocumentStore) -> None:
        self.store = store

    async def get_by_id(self, catalog_id: str) -> CatalogItemDto | None:
        document = await self.store.get(catalog_id)
        if not document or document.get("type") != "catalog-metadata":
            return None
        return CatalogItemDto(id=document["id"], **document["data"])

    async def get_by_source_id(self, source_id: str) -> CatalogItemDto | None:
        documents = await self.store.find(
            "catalog-metadata",
            filters={"sourceId": source_id},
        )
        if not documents:
            return None
        document = documents[0]
        return CatalogItemDto(id=document["id"], **document["data"])


class PlayerSessionService:
    def __init__(self, store: DocumentStore) -> None:
        self.store = store

    @staticmethod
    def _dto(document: dict[str, Any]) -> PlayerSessionDto:
        return PlayerSessionDto(
            id=document["id"],
            created_at=document["createdAt"],
            updated_at=document["updatedAt"],
            **document["data"],
        )

    async def get(self, session_id: str, user_id: str) -> PlayerSessionDto | None:
        document = await self.store.get(session_id)
        if (
            not document
            or document.get("type") != "PlayerSession"
            or document["data"].get("userId") != user_id
        ):
            return None
        return self._dto(document)

    async def list(self, user_id: str) -> list[PlayerSessionDto]:
        return [
            self._dto(document)
            for document in await self.store.find(
                "PlayerSession",
                filters={"userId": user_id},
            )
        ]

    async def create(self, dto: PlayerSessionDto) -> PlayerSessionDto:
        data = dto.model_dump(
            by_alias=True,
            exclude={"id", "createdAt", "updatedAt"},
        )
        document = new_document(
            "PlayerSession",
            data,
            prefix="PlayerSession",
            partition=dto.user_id,
        )
        return self._dto(await self.store.create(document))

    async def update(
        self,
        existing: PlayerSessionDto,
        updates: PlayerSessionDto,
    ) -> PlayerSessionDto:
        document = await self.store.get(existing.id)
        if not document:
            raise KeyError(existing.id)
        document["data"].update(
            {
                "type": updates.type,
                "name": updates.name,
                "playlistId": updates.playlist_id,
                "catalogIds": distinct(updates.catalog_ids),
                "learningObjectsStream": distinct(
                    updates.learning_objects_stream
                ),
                "messageCount": updates.message_count,
            }
        )
        document["updatedAt"] = now_iso()
        return self._dto(await self.store.replace(document))

    async def delete(self, existing: PlayerSessionDto) -> None:
        document = await self.store.get(existing.id)
        if not document:
            return
        document["deleted"] = True
        document["updatedAt"] = now_iso()
        await self.store.replace(document)


class LearnerProgressService:
    def __init__(self, store: DocumentStore) -> None:
        self.store = store

    @staticmethod
    def _dto(document: dict[str, Any]) -> LearnerProgressDto:
        return LearnerProgressDto(
            id=document["id"],
            created_at=document["createdAt"],
            updated_at=document["updatedAt"],
            **document["data"],
        )

    async def get_by_id(self, progress_id: str) -> LearnerProgressDto | None:
        document = await self.store.get(progress_id)
        if not document or document.get("type") != "LearnerProgress":
            return None
        return self._dto(document)

    async def get_for_catalog(
        self,
        user_id: str,
        catalog_id: str,
    ) -> LearnerProgressDto | None:
        documents = await self.store.find(
            "LearnerProgress",
            filters={"userId": user_id, "catalogId": catalog_id},
        )
        return self._dto(documents[0]) if documents else None

    async def list(self, user_id: str) -> list[LearnerProgressDto]:
        return [
            self._dto(document)
            for document in await self.store.find(
                "LearnerProgress",
                filters={"userId": user_id},
            )
        ]

    async def create(self, dto: LearnerProgressDto) -> LearnerProgressDto:
        data = dto.model_dump(
            by_alias=True,
            exclude={"id", "createdAt", "updatedAt"},
        )
        document = new_document(
            "LearnerProgress",
            data,
            prefix="LearnerProgress",
            partition=dto.user_id,
        )
        return self._dto(await self.store.create(document))

    async def update(
        self,
        existing: LearnerProgressDto,
        updates: LearnerProgressDto,
    ) -> LearnerProgressDto:
        document = await self.store.get(existing.id)
        if not document:
            raise KeyError(existing.id)
        document["data"].update(
            {
                "catalogName": updates.catalog_name,
                "state": updates.state,
                "progress": updates.progress,
                "secondsWatched": updates.seconds_watched,
            }
        )
        document["updatedAt"] = now_iso()
        return self._dto(await self.store.replace(document))

    async def delete(self, existing: LearnerProgressDto) -> None:
        document = await self.store.get(existing.id)
        if not document:
            return
        document["deleted"] = True
        document["updatedAt"] = now_iso()
        await self.store.replace(document)

    async def bulk(
        self,
        user_ids: list[str],
        catalog_ids: list[str],
    ) -> list[LearnerProgressDto]:
        results = []
        for user_id in user_ids:
            for dto in await self.list(user_id):
                if dto.catalog_id in catalog_ids:
                    results.append(dto)
        return results


class LearningObjectService:
    def __init__(
        self,
        store: DocumentStore,
        catalog: CatalogService,
        processor: MicrosoftLearnProcessor,
    ) -> None:
        self.store = store
        self.catalog = catalog
        self.processor = processor

    @staticmethod
    def _dto(document: dict[str, Any]) -> LearningObjectDto:
        return LearningObjectDto(
            id=document["id"],
            was_generated_by_ai=True,
            **document["data"],
        )

    async def list_for_session(
        self,
        session_id: str,
        user_id: str,
    ) -> list[LearningObjectDto]:
        return [
            self._dto(document)
            for document in await self.store.find(
                "LearningObject",
                filters={"sessionId": session_id, "userId": user_id},
            )
        ]

    async def get_ai(self, object_id: str) -> LearningObjectDto | None:
        document = await self.store.get(object_id)
        if (
            not document
            or document.get("type") != "LearningObject"
            or "userId" not in document.get("data", {})
        ):
            return None
        return self._dto(document)

    async def create_ai(self, dto: LearningObjectDto) -> LearningObjectDto:
        data = dto.model_dump(
            by_alias=True,
            exclude={
                "id",
                "children",
                "wasGeneratedByAI",
                "ancestorCatalogIds",
                "source",
                "sourceId",
            },
            exclude_none=True,
        )
        document = new_document(
            "LearningObject",
            data,
            prefix="LearningObject",
            partition=dto.user_id or "",
        )
        return self._dto(await self.store.create(document))

    async def first_completed(
        self,
        catalog_id: str,
        object_type: LearningObjectType,
    ) -> LearningObjectDto | None:
        documents = await self.store.find(
            "LearningObject",
            filters={
                "catalogId": catalog_id,
                "type": object_type,
                "generationStatus": LearningObjectGenerationStatus.COMPLETED,
            },
        )
        return self._dto(documents[0]) if documents else None

    async def update_ai(
        self,
        existing: LearningObjectDto,
        updates: LearningObjectDto,
    ) -> LearningObjectDto:
        document = await self.store.get(existing.id)
        if not document:
            raise KeyError(existing.id)
        if updates.generation_status is not None:
            document["data"]["generationStatus"] = updates.generation_status
        if (
            existing.type == LearningObjectType.INLINE_MARKDOWN
            and updates.inline_markdown is not None
        ):
            document["data"]["inlineMarkdown"] = updates.inline_markdown.model_dump(
                by_alias=True
            )
        document["updatedAt"] = now_iso()
        return self._dto(await self.store.replace(document))

    async def delete_ai(self, existing: LearningObjectDto) -> None:
        document = await self.store.get(existing.id)
        if document:
            await self.store.delete(document)

    async def get_for_catalog(
        self,
        catalog_id: str,
    ) -> LearningObjectDto | None:
        item = await self.catalog.get_by_id(catalog_id)
        if not item:
            results = await self.processor.process(catalog_id, catalog_id)
            return self.map_hierarchy(results) if results else None

        if item.provider == CatalogProvider.MS_LEARN:
            if item.learning_object_type not in {
                CatalogLearningObjectType.MODULE,
                CatalogLearningObjectType.LEARNING_PATH,
            }:
                return self._catalog_detail(item, CatalogSource.MICROSOFT_LEARN)
            results = await self.processor.process(item.source_id, catalog_id)
            return self.map_hierarchy(results) if results else None

        if item.provider == CatalogProvider.YOUTUBE:
            return LearningObjectDto(
                id=catalog_id,
                name=item.title,
                description=item.description,
                position="0",
                type=LearningObjectType.VIDEO,
                catalog_id=catalog_id,
                video=VideoMetadata(
                    is_embed=True,
                    url=item.source_url,
                    transcript=item.transcript_blob_name,
                ),
                source=CatalogSource.YOUTUBE,
                source_id=item.source_id,
            )

        source = (
            CatalogSource.LINKEDIN_LEARNING
            if item.provider == CatalogProvider.LINKEDIN
            else CatalogSource.SKILLING_SESSION
        )
        return self._catalog_detail(item, source)

    @staticmethod
    def _catalog_detail(
        item: CatalogItemDto,
        source: CatalogSource,
    ) -> LearningObjectDto:
        return LearningObjectDto(
            id=item.id,
            name=item.title,
            description=item.description,
            position="0",
            type=LearningObjectType.CATALOG_DETAIL,
            catalog_id=item.id,
            catalog_detail={},
            source=source,
            source_id=item.source_id,
        )

    @staticmethod
    def map_hierarchy(
        documents: list[LearningObjectDto],
    ) -> LearningObjectDto:
        if not documents:
            raise ValueError("Cannot map an empty learning object collection")
        if len(documents) == 1:
            return documents[0]
        level_three = [
            item for item in documents if item.type == LearningObjectType.LEVEL_THREE
        ]
        level_two = [
            item for item in documents if item.type == LearningObjectType.LEVEL_TWO
        ]
        if len(level_three) == 1:
            root = level_three[0]
            for parent in level_two:
                parent.children = [
                    item
                    for item in documents
                    if parent.catalog_id in item.ancestor_catalog_ids
                    and item.type
                    not in {
                        LearningObjectType.LEVEL_THREE,
                        LearningObjectType.LEVEL_TWO,
                    }
                ]
                root.children.append(parent)
            return root
        if len(level_two) == 1:
            root = level_two[0]
            root.children = [
                item
                for item in documents
                if root.catalog_id in item.ancestor_catalog_ids
                and item.type != LearningObjectType.LEVEL_TWO
            ]
            return root
        raise ValueError("Cannot determine the root learning object")


class ContentService:
    FOLDERS = (
        "Video",
        "Close Caption",
        "Download Resources",
        "Transcript",
        "Thumbnail image",
    )

    def __init__(self, storage: ContentStorage) -> None:
        self.storage = storage

    async def list(
        self,
        catalog_id: str | None,
        download_url: Any,
    ) -> dict[str, list[ContentResponse]]:
        result: dict[str, list[ContentResponse]] = {}
        for folder in self.FOLDERS:
            prefix = (
                f"{catalog_id.rstrip('/')}/{folder}/"
                if catalog_id
                else f"{folder}/"
            )
            files = []
            for name in await self.storage.list_names(prefix):
                suffix = PurePosixPath(name).suffix.lstrip(".").lower()
                if suffix == "url":
                    stored = await self.storage.read(name)
                    text = stored.data.decode("utf-8") if stored else ""
                    url = next(
                        (
                            line[4:].strip()
                            for line in text.splitlines()
                            if line.lower().startswith("url=")
                        ),
                        None,
                    )
                else:
                    url = await self.storage.public_url(name)
                    if url is None:
                        url = download_url(name)
                files.append(
                    ContentResponse(
                        name=PurePosixPath(name).name,
                        type=suffix,
                        url=url,
                    )
                )
            result[folder] = files
        return result


class Services:
    def __init__(self, settings: Settings, resources: StoreResources) -> None:
        self.resources = resources
        self.catalog = CatalogService(resources.catalog)
        self.sessions = PlayerSessionService(resources.main)
        self.progress = LearnerProgressService(resources.main)
        self.ms_learn = MicrosoftLearnProcessor(settings, self.catalog)
        self.learning_objects = LearningObjectService(
            resources.main,
            self.catalog,
            self.ms_learn,
        )
        self.content = ContentService(resources.content)

    async def close(self) -> None:
        await self.ms_learn.close()
        await self.resources.close()

