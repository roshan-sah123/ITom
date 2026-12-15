"""Loopback staging reads of persisted native source records."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.location_reviews import local_client
from app.api.v1.endpoints.module_access import authorized, require_local_module
from app.core.database import get_db
from app.repositories.governance_repository import GovernanceRepository
from app.schemas.governance import (
    GovernanceSource, GovernanceSources, MasterCoverageFilters, MasterDeviceType, MasterLastSeen,
    MasterPlatform, PlatformCoverageExport, PlatformCoveragePage, PlatformFilter, RecordsPage,
)
from app.services.governance_service import GovernanceService


def governance_access(request: Request, response: Response):
    require_local_module(request, "Governance")
    response.headers["Cache-Control"] = "no-store"


def require_record_access(request: Request):
    if not local_client(request) and not authorized(request):
        raise HTTPException(401, "Enter the shared module access key to view inventory records.")


router = APIRouter(prefix="/governance", tags=["Governance"], dependencies=[Depends(governance_access)])


def governance_service(session: AsyncSession = Depends(get_db)):
    return GovernanceService(GovernanceRepository(session))


def master_coverage_filters(
    device_type: list[MasterDeviceType] | None = Query(None, max_length=4),
    platform: list[MasterPlatform] | None = Query(None, max_length=3),
    last_seen: MasterLastSeen | None = None,
) -> MasterCoverageFilters:
    return MasterCoverageFilters(device_type=device_type or [], platform=platform or [], last_seen=last_seen)


def require_master_filter_scope(platform_filter: PlatformFilter, filters: MasterCoverageFilters):
    if platform_filter != PlatformFilter.all and (filters.device_type or filters.platform or filters.last_seen):
        raise HTTPException(422, "Device, platform, and last-seen filters apply only to Master data.")


@router.get("/sources", response_model=GovernanceSources)
async def sources(service: GovernanceService = Depends(governance_service)):
    try:
        return await service.sources()
    except SQLAlchemyError:
        raise HTTPException(503, "Governance sources unavailable.") from None


@router.get("/records", response_model=RecordsPage, response_model_exclude_unset=True,
            dependencies=[Depends(require_record_access)])
async def records(source: GovernanceSource, page: int = Query(1, ge=1, le=10000),
                  page_size: int = Query(25, ge=1, le=100), service: GovernanceService = Depends(governance_service)):
    try:
        return await service.records(source, page, page_size)
    except SQLAlchemyError:
        raise HTTPException(503, "Governance records unavailable.") from None


@router.get("/platform-coverage", response_model=PlatformCoveragePage, response_model_exclude_none=True)
async def platform_coverage(request: Request, platform_filter: PlatformFilter = Query(PlatformFilter.all, alias="filter"),
                            page: int = Query(1, ge=1, le=10000), page_size: int = Query(25, ge=1, le=100),
                            include_items: bool = True, service: GovernanceService = Depends(governance_service),
                            filters: MasterCoverageFilters = Depends(master_coverage_filters)):
    require_master_filter_scope(platform_filter, filters)
    if include_items:
        require_record_access(request)
    try:
        return await service.platform_coverage(platform_filter, page, page_size, include_items, filters=filters)
    except SQLAlchemyError:
        raise HTTPException(503, "Platform coverage unavailable.") from None


@router.get("/platform-coverage-export", response_model=PlatformCoverageExport, response_model_exclude_none=True)
async def platform_coverage_export(request: Request,
                                   platform_filter: Literal["all", "crowdstrike", "ivanti"] = Query(alias="filter"),
                                   service: GovernanceService = Depends(governance_service),
                                   filters: MasterCoverageFilters = Depends(master_coverage_filters)):
    scope = PlatformFilter(platform_filter)
    require_master_filter_scope(scope, filters)
    require_record_access(request)
    try:
        result = await service.platform_coverage(scope, 1, None, True, filters=filters)
        return {"total": result["total"], "items": result["items"]}
    except SQLAlchemyError:
        raise HTTPException(503, "Platform coverage export unavailable.") from None
