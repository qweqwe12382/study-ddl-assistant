from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import MAX_TEXT_CHARS
from app.schemas.timestamps import UtcDateTime


Tag = Annotated[str, Field(max_length=100)]
ProcessingStatus = Literal["pending", "processing", "processed", "failed"]


class MaterialManualCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    course_id: int | None = None
    original_filename: str = Field(min_length=1, max_length=255)
    file_type: str | None = Field(default=None, max_length=30)
    material_type: str | None = Field(default=None, max_length=50)
    extracted_text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    summary: str | None = Field(default=None, max_length=4000)
    tags: list[Tag] = Field(default_factory=list, max_length=30)
    source_time: datetime | None = None
class MaterialUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    course_id: int | None = None
    original_filename: str | None = Field(default=None, min_length=1, max_length=255)
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    file_type: str | None = Field(default=None, max_length=30)
    extracted_text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    material_type: str | None = Field(default=None, max_length=50)
    summary: str | None = Field(default=None, max_length=4000)
    tags: list[Tag] | None = Field(default=None, max_length=30)


class MaterialRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    navigation_key: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(ge=1)
    course_id: int | None
    original_filename: str
    display_name: str | None = None
    stored_path: str | None
    file_type: str | None
    file_size: int | None
    content_hash: str | None
    material_type: str | None
    summary: str | None
    tags: list[str]
    source_time: UtcDateTime | None
    processing_status: ProcessingStatus
    processing_error: str | None
    extraction_status: str
    extraction_provider: str | None
    extraction_error: str | None
    extracted_at: UtcDateTime | None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class MaterialRead(MaterialRow):
    extracted_text: str | None
    extraction_result: dict | None


class MaterialSearchRead(MaterialRow):
    has_extracted_text: bool
    """Material row with optional evidence for a keyword match."""

    text_preview: str | None = None
    matched_fields: list[str] = Field(default_factory=list)
    match_snippets: list[str] = Field(default_factory=list)
