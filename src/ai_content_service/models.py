from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


def to_camel(value: str) -> str:
    head, *tail = value.split("_")
    return head + "".join(part.capitalize() for part in tail)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        use_enum_values=True,
        extra="ignore",
    )


class CatalogProvider(StrEnum):
    SIMULIVE = "simulive"
    YOUTUBE = "youtube"
    MS_LEARN = "mslearn"
    LINKEDIN = "linkedin"


class CatalogLearningObjectType(StrEnum):
    MODULE = "module"
    LEARNING_PATH = "learningpath"
    APPLIED_SKILL = "appliedskill"
    EXAM = "exam"
    COURSE = "course"
    VIDEO = "video"
    CERTIFICATE = "cert"
    ILT_COURSE = "iltcourse"
    PRACTICE_ASSESSMENT = "practiceassessment"
    SKILLING_SESSION = "skillingsession"


class CatalogItemRelation(ApiModel):
    id: str
    source_id: str
    source_url: str
    learning_object_type: str


class CatalogItemThumbnail(ApiModel):
    url: str
    length: str | None = None
    width: str | None = None

    @field_validator("length", "width", mode="before")
    @classmethod
    def stringify_number(cls, value: Any) -> str | None:
        return None if value is None else str(value)


class CatalogItemDto(ApiModel):
    id: str
    status: str
    gated: bool
    title: str
    description: str
    prerequisites: str
    learning_objective: str
    subjects: list[str] = Field(default_factory=list)
    levels: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    products: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    locale: str
    format: str
    lengths_in_minutes: int
    contributors: list[str] = Field(default_factory=list)
    provider: CatalogProvider
    source_id: str
    source_url: str
    learning_object_type: CatalogLearningObjectType
    transcript_blob_name: str | None = Field(default=None, alias="transcript")
    thumbnail: CatalogItemThumbnail | None = None
    related_items: list[CatalogItemRelation] = Field(
        default_factory=list,
        alias="relatedLearningObjects",
    )


class LearnerProgressState(StrEnum):
    NOT_STARTED = "NotStarted"
    STARTED = "Started"
    COMPLETED = "Completed"


class LearnerProgressDto(ApiModel):
    id: str
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    user_id: str
    catalog_id: str = Field(min_length=1)
    catalog_name: str = Field(min_length=1)
    state: LearnerProgressState
    progress: float = Field(ge=0, le=100)
    seconds_watched: int | None = None


class PlayerSessionType(StrEnum):
    AGENT_CHAT = "AgentChat"
    CONTENT_CONSUMPTION = "ContentConsumption"
    PLAYLIST_CONSUMPTION = "PlaylistConsumption"


class PlayerSessionDto(ApiModel):
    id: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    user_id: str
    type: PlayerSessionType
    playlist_id: str | None = None
    catalog_ids: list[str] = Field(default_factory=list)
    learning_objects_stream: list[str] = Field(default_factory=list)
    message_count: int = Field(default=0, ge=0)
    name: str


class CreatePlayerSessionRequest(ApiModel):
    type: PlayerSessionType
    name: str
    playlist_id: str | None = None
    message_count: int = Field(default=0, ge=0)
    catalog_ids: list[str] = Field(default_factory=list)
    learning_objects_stream: list[str] = Field(default_factory=list)


class LearningObjectType(StrEnum):
    LEVEL_THREE = "LevelThree"
    LEVEL_TWO = "LevelTwo"
    INLINE_MARKDOWN = "InlineMarkdown"
    VIDEO = "Video"
    AUDIO = "Audio"
    SIMULIVE = "Simulive"
    WEB_EMBED = "WebEmbed"
    CATALOG_DETAIL = "CatalogDetail"


class LearningObjectGenerationStatus(StrEnum):
    PENDING = "Pending"
    PROCESSING = "Processing"
    SCRIPT_GENERATING = "ScriptGenerating"
    SCRIPT_GENERATED = "ScriptGenerated"
    AUDIO_GENERATING = "AudioGenerating"
    COMPLETED = "Completed"
    FAILED = "Failed"


class CatalogSource(StrEnum):
    MICROSOFT_LEARN = "MicrosoftLearn"
    LINKEDIN_LEARNING = "LinkedInLearning"
    YOUTUBE = "YouTube"
    SKILLING_SESSION = "SkillingSession"


class InlineMarkdownMetadata(ApiModel):
    content: str


class VideoMetadata(ApiModel):
    is_embed: bool
    url: str
    transcript: str | None = None


class AudioMetadata(ApiModel):
    url: str
    transcript: str | None = None


class WebEmbedMetadata(ApiModel):
    url: str
    fallback_text: str


class LearningObjectDto(ApiModel):
    id: str
    name: str
    description: str | None = None
    position: str
    type: LearningObjectType
    catalog_id: str | None = None
    ancestor_catalog_ids: list[str] = Field(default_factory=list)
    was_generated_by_ai: bool = False
    user_id: str | None = None
    session_id: str | None = None
    generation_status: LearningObjectGenerationStatus | None = None
    children: list["LearningObjectDto"] = Field(default_factory=list)
    inline_markdown: InlineMarkdownMetadata | None = None
    video: VideoMetadata | None = None
    audio: AudioMetadata | None = None
    web_embed: WebEmbedMetadata | None = None
    simulive: dict[str, Any] | None = None
    catalog_detail: dict[str, Any] | None = None
    source: CatalogSource | None = None
    source_id: str | None = None


class CreateTextSummaryLearningObjectRequest(ApiModel):
    name: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    catalog_id: str = Field(min_length=1)


class CreatePodcastLearningObjectRequest(ApiModel):
    session_id: str = Field(min_length=1)
    catalog_id: str = Field(min_length=1)


class ContentResponse(ApiModel):
    name: str
    type: str
    url: str | None = None

