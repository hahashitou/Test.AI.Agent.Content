from collections import defaultdict
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from .models import (
    CreatePlayerSessionRequest,
    CreatePodcastLearningObjectRequest,
    CreateTextSummaryLearningObjectRequest,
    InlineMarkdownMetadata,
    LearnerProgressDto,
    LearnerProgressState,
    LearningObjectDto,
    LearningObjectGenerationStatus,
    LearningObjectType,
    PlayerSessionDto,
    PlayerSessionType,
)
from .services import Services

router = APIRouter(prefix="/v1")


def services(request: Request) -> Services:
    return request.app.state.services


def user_id(request: Request) -> str:
    settings = request.app.state.settings
    value = request.headers.get(settings.user_header)
    if value:
        return value
    if settings.allow_anonymous:
        return settings.anonymous_user_id
    raise HTTPException(status_code=401, detail="Authenticated user ID is required")


def apply_select(values: list[Any], select: str | None) -> list[dict[str, Any]]:
    dumps = [value.model_dump(by_alias=True, mode="json") for value in values]
    if not select:
        return dumps
    fields = {field.strip() for field in select.split(",") if field.strip()}
    return [{key: value for key, value in item.items() if key in fields} for item in dumps]


@router.get("/Catalog/{catalog_id}", name="get_catalog_item")
async def get_catalog(
    catalog_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    del current_user
    item = await svc.catalog.get_by_id(catalog_id)
    if not item:
        raise HTTPException(status_code=404)
    return item


@router.get("/Content/all-content", name="get_all_content")
async def get_all_content(
    request: Request,
    catalog_id: str | None = Query(default=None, alias="catalogId"),
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    del current_user

    def download_url(name: str) -> str:
        return (
            str(request.url_for("download_content"))
            + f"?blobName={quote(name, safe='')}"
        )

    return await svc.content.list(catalog_id, download_url)


@router.get("/Content/download", name="download_content")
async def download_content(
    blob_name: str = Query(alias="blobName"),
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> StreamingResponse:
    del current_user
    try:
        stored = await svc.resources.content.read(blob_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not stored:
        raise HTTPException(
            status_code=404,
            detail=f"The requested blob '{blob_name}' was not found in the storage.",
        )
    return StreamingResponse(
        iter([stored.data]),
        media_type=stored.content_type,
        headers={"Content-Disposition": f'attachment; filename="{stored.name}"'},
    )


@router.get("/PlayerSessions")
async def list_player_sessions(
    select: str | None = Query(default=None, alias="$select"),
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    return apply_select(await svc.sessions.list(current_user), select)


@router.get("/PlayerSessions/{session_id}")
async def get_player_session(
    session_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    dto = await svc.sessions.get(session_id, current_user)
    if not dto:
        raise HTTPException(status_code=404)
    return dto


@router.post("/PlayerSessions")
async def create_player_session(
    value: CreatePlayerSessionRequest,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    return await svc.sessions.create(
        PlayerSessionDto(
            user_id=current_user,
            **value.model_dump(),
        )
    )


@router.put("/PlayerSessions/{session_id}")
async def update_player_session(
    session_id: str,
    value: PlayerSessionDto,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    if value.user_id != current_user:
        raise HTTPException(
            status_code=400,
            detail="Cannot update a session that does not belong to you.",
        )
    existing = await svc.sessions.get(session_id, current_user)
    if not existing:
        raise HTTPException(status_code=404)
    if (
        existing.playlist_id is not None
        and value.type == PlayerSessionType.CONTENT_CONSUMPTION
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot change a playlist-based session to a content "
                "consumption session."
            ),
        )
    if (
        existing.playlist_id is not None or existing.catalog_ids
    ) and value.type == PlayerSessionType.AGENT_CHAT:
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot change a playlist or content based session to an "
                "agent chat only session."
            ),
        )
    return await svc.sessions.update(existing, value)


@router.delete("/PlayerSessions/{session_id}", status_code=204)
async def delete_player_session(
    session_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Response:
    existing = await svc.sessions.get(session_id, current_user)
    if not existing:
        raise HTTPException(status_code=404)
    await svc.sessions.delete(existing)
    return Response(status_code=204)


@router.get("/LearnerProgress")
async def list_learner_progress(
    select: str | None = Query(default=None, alias="$select"),
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    return apply_select(await svc.progress.list(current_user), select)


@router.get("/LearnerProgress/Catalog/{catalog_id}")
async def get_learner_progress_for_catalog(
    catalog_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    dto = await svc.progress.get_for_catalog(current_user, catalog_id)
    if dto:
        return dto
    catalog = await svc.catalog.get_by_id(catalog_id)
    return await svc.progress.create(
        LearnerProgressDto(
            id="",
            user_id=current_user,
            catalog_id=catalog_id,
            catalog_name=catalog.title if catalog else catalog_id,
            progress=0,
            state=LearnerProgressState.NOT_STARTED,
        )
    )


@router.put("/LearnerProgress/{progress_id}")
async def update_learner_progress(
    progress_id: str,
    value: LearnerProgressDto,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    existing = await svc.progress.get_by_id(progress_id)
    if not existing:
        raise HTTPException(status_code=404)
    if existing.user_id != current_user:
        raise HTTPException(
            status_code=400,
            detail="Cannot update a session that does not belong to you.",
        )
    if existing.catalog_id != value.catalog_id:
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot change the catalog ID of an existing learner "
                "progress record."
            ),
        )
    if (
        existing.state == LearnerProgressState.COMPLETED
        and value.state != LearnerProgressState.COMPLETED
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot change the state of a completed learner progress "
                "record to a non-completed state."
            ),
        )
    if (
        existing.state != LearnerProgressState.NOT_STARTED
        and value.state == LearnerProgressState.NOT_STARTED
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot change the state of a learner progress record to "
                "NotStarted once it has progressed."
            ),
        )
    return await svc.progress.update(existing, value)


@router.delete("/LearnerProgress/{progress_id}", status_code=204)
async def delete_learner_progress(
    progress_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Response:
    existing = await svc.progress.get_by_id(progress_id)
    if not existing or existing.user_id != current_user:
        raise HTTPException(status_code=404)
    await svc.progress.delete(existing)
    return Response(status_code=204)


@router.get("/LearnerProgress/Bulk")
async def bulk_learner_progress(
    user_ids: list[str] = Query(alias="userIds"),
    catalog_ids: list[str] = Query(alias="catalogIds"),
    svc: Services = Depends(services),
) -> Any:
    if not user_ids:
        raise HTTPException(
            status_code=400,
            detail="At least one user ID must be provided.",
        )
    if not catalog_ids:
        raise HTTPException(
            status_code=400,
            detail="At least one catalog ID must be provided.",
        )
    grouped: dict[str, list[LearnerProgressDto]] = defaultdict(list)
    for item in await svc.progress.bulk(user_ids, catalog_ids):
        grouped[item.user_id].append(item)
    return grouped


@router.get("/LearningObjects/Catalog/{catalog_id}")
async def get_learning_object_for_catalog(
    catalog_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    del current_user
    dto = await svc.learning_objects.get_for_catalog(catalog_id)
    if not dto:
        raise HTTPException(status_code=404)
    return dto


@router.get("/LearningObjects/Sessions/{session_id}")
async def list_learning_objects_for_session(
    session_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    return await svc.learning_objects.list_for_session(session_id, current_user)


@router.get("/LearningObjects/{object_id}")
async def get_learning_object(
    object_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    dto = await svc.learning_objects.get_ai(object_id)
    if not dto:
        raise HTTPException(status_code=404)
    if dto.user_id != current_user:
        raise HTTPException(status_code=401)
    return dto


@router.post("/LearningObjects/Summary")
async def create_summary(
    value: CreateTextSummaryLearningObjectRequest,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    existing = await svc.learning_objects.first_completed(
        value.catalog_id,
        LearningObjectType.INLINE_MARKDOWN,
    )
    return await svc.learning_objects.create_ai(
        LearningObjectDto(
            id="",
            name=value.name,
            catalog_id=value.catalog_id,
            user_id=current_user,
            session_id=value.session_id,
            position="0",
            description="",
            type=LearningObjectType.INLINE_MARKDOWN,
            inline_markdown=InlineMarkdownMetadata(
                content=(
                    existing.inline_markdown.content
                    if existing and existing.inline_markdown
                    else ""
                )
            ),
            was_generated_by_ai=True,
            generation_status=(
                LearningObjectGenerationStatus.COMPLETED
                if existing
                else LearningObjectGenerationStatus.PENDING
            ),
        )
    )


@router.post("/LearningObjects/Podcast")
async def create_podcast(
    value: CreatePodcastLearningObjectRequest,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    existing = await svc.learning_objects.first_completed(
        value.catalog_id,
        LearningObjectType.AUDIO,
    )
    if not existing or not existing.audio:
        raise HTTPException(status_code=404)
    return await svc.learning_objects.create_ai(
        LearningObjectDto(
            id="",
            name=existing.name,
            catalog_id=value.catalog_id,
            user_id=current_user,
            session_id=value.session_id,
            position="0",
            description="",
            type=LearningObjectType.AUDIO,
            audio=existing.audio,
            was_generated_by_ai=True,
            generation_status=LearningObjectGenerationStatus.COMPLETED,
        )
    )


@router.put("/LearningObjects/AI/{object_id}")
async def update_ai_learning_object(
    object_id: str,
    value: LearningObjectDto = Body(),
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Any:
    if not value.was_generated_by_ai:
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot use AI learning object update endpoint for non-ai "
                "learning objects"
            ),
        )
    existing = await svc.learning_objects.get_ai(object_id)
    if not existing:
        raise HTTPException(status_code=404)
    if existing.user_id != current_user:
        raise HTTPException(status_code=404)
    return await svc.learning_objects.update_ai(existing, value)


@router.delete("/LearningObjects/AI/{object_id}", status_code=204)
async def delete_ai_learning_object(
    object_id: str,
    current_user: str = Depends(user_id),
    svc: Services = Depends(services),
) -> Response:
    existing = await svc.learning_objects.get_ai(object_id)
    if not existing or existing.user_id != current_user:
        raise HTTPException(status_code=404)
    await svc.learning_objects.delete_ai(existing)
    return Response(status_code=204)

