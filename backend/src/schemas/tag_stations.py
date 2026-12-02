"""HTTP schemas for paper-tag reconciliation and the pick ledger."""
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.domain.tag_station import MAX_VOCAB

_TAG_PATTERN = r"^[a-z][a-z0-9_]*$"


class TagStationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    name: str = Field(min_length=1, max_length=120)
    local_vocab: list[str] = Field(min_length=1, max_length=MAX_VOCAB)
    central_vocab: list[str] = Field(min_length=1, max_length=MAX_VOCAB)

    @field_validator("local_vocab", "central_vocab")
    @classmethod
    def _valid_names(cls, values):
        import re
        if any(not re.fullmatch(_TAG_PATTERN, value) for value in values):
            raise ValueError("Tag names must match [a-z][a-z0-9_]*.")
        return values


class TagStationItem(BaseModel):
    id: UUID
    code: str
    name: str
    local_vocab: list[str]
    central_vocab: list[str]
    record_seq: int
    fit_version: int
    created_at: datetime


class DoubleRecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    garment_ref: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    local_tags: str = Field(min_length=1, max_length=512)
    central_tags: str = Field(min_length=1, max_length=512)


class DoubleRecordItem(BaseModel):
    id: UUID
    station_id: UUID
    sequence: int
    garment_ref: str
    local_tags: str
    central_tags: str
    created_at: datetime


class FitItem(BaseModel):
    station_id: UUID
    version: int
    matched_garments: int
    record_count: int
    mappings: list[list[tuple[str, str]]]
    created_at: datetime


class RefitItem(BaseModel):
    station_id: UUID
    version: int
    matched_garments: int
    record_count: int
    mappings: list[list[tuple[str, str]]]
    quarantined: list[dict[str, str]]


class GarmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    size_band: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    local_tags: str = Field(min_length=1, max_length=512)


class GarmentItem(BaseModel):
    id: str
    station_id: UUID
    size_band: str
    local_tags: str
    state: str
    quarantine_reason: str | None
    created_at: datetime


class RequisitionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    size_band: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    required_tags: str = Field(min_length=1, max_length=512)
    location: str | None = Field(default=None, max_length=64)


class RequisitionItem(BaseModel):
    id: str
    station_id: UUID
    size_band: str
    required_tags: str
    location: str | None
    created_at: datetime


class AllocationItem(BaseModel):
    id: UUID
    requisition_id: str
    garment_id: str
    basis: str
    sequence: int
    fit_version: int
    active: bool
    created_at: datetime


class PickResult(BaseModel):
    requisition_id: str
    garment_id: str
    station_id: UUID
    basis: str
    sequence: int
    fit_version: int
    state: str


class ReadbackItem(BaseModel):
    requisition_id: str
    original: list[str]
    supplements: list[dict[str, Any]]
    active: AllocationItem | None
