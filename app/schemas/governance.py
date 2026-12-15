from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class GovernanceSource(str, Enum):
    INTUNE = "INTUNE"
    IVANTI = "IVANTI"
    CROWDSTRIKE = "CROWDSTRIKE"


class SourceSnapshot(BaseModel):
    source: GovernanceSource
    active_records: int
    last_success_at: str | None
    last_attempt_status: str | None


class GovernanceSources(BaseModel):
    sources: list[SourceSnapshot]


class NativeRecord(BaseModel):
    name: str | None
    source_id: str | None
    os: str | None
    serial: str | None
    user: str | None
    last_seen: str | None
    source_fields: dict[str, str | float] | None = None


class RecordsPage(BaseModel):
    items: list[NativeRecord]
    total: int
    page: int
    page_size: int


class PlatformFilter(str, Enum):
    all = "all"
    crowdstrike = "crowdstrike"
    ivanti = "ivanti"
    missing_crowdstrike = "missing_crowdstrike"
    missing_ivanti = "missing_ivanti"


MasterDeviceType = Literal["workstation", "laptop", "desktop", "server"]
MasterPlatform = Literal["crowdstrike_only", "ivanti_only", "both"]
MasterLastSeen = Literal["1", "5", "15", "30", "over_30", "unknown"]


class MasterCoverageFilters(BaseModel):
    device_type: list[MasterDeviceType] = Field(default_factory=list)
    platform: list[MasterPlatform] = Field(default_factory=list)
    last_seen: MasterLastSeen | None = None


class PlatformSummary(BaseModel):
    names: int
    crowdstrike: int
    ivanti: int


class PlatformCoverageItem(BaseModel):
    name: str
    crowdstrike: bool
    ivanti: bool
    os: str | None = None
    serial: str | None = None
    last_signed_in_user: str | None = None
    last_seen: str | None = None
    user_email: str | None = None
    device_type: str | None = None
    workstation_subtype: str | None = None


class PlatformCoveragePage(BaseModel):
    summary: PlatformSummary
    total: int
    page: int
    page_size: int
    items: list[PlatformCoverageItem]


class PlatformCoverageExport(BaseModel):
    total: int
    items: list[PlatformCoverageItem]
