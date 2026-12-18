"""Read native records and compare hostname sets without merging device identities."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import DateTime, Float, Numeric, String, and_, case, cast, func, literal, or_, select, true, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ci import ConfigurationItem as CI
from app.models.sync import SyncRun
from app.schemas.governance import GovernanceSource, MasterCoverageFilters, PlatformFilter


# Device observation timestamps, not login, ingestion, or pipeline timestamps.
NATIVE_KEYS = {
    GovernanceSource.INTUNE: ("last_sync_date_time", "user_principal_name"),
    GovernanceSource.IVANTI: ("last_checkin_datetime", "last_signed_in_user"),
    GovernanceSource.CROWDSTRIKE: ("last_seen", "last_signed_in_user"),
    GovernanceSource.ZSCALER: (None, "registered_user"),
}

SOURCE_FIELD_KEYS = {
    GovernanceSource.IVANTI: {
        "device_name": ("ivanti_device_name", 255), "display_name": ("ivanti_display_name", 255),
        "type": ("ivanti_type", 128), "system_type": ("ivanti_system_type", 128),
        "owner_email": ("ivanti_owner_email", 256), "primary_owner_email": ("ivanti_primary_owner_email", 256),
        "compliance_status": ("compliance_status", 128),
    },
    GovernanceSource.CROWDSTRIKE: {
        "agent_version": ("agent_version", 128), "product_type_desc": ("product_type_desc", 128),
        "email": ("user_email", 256),
    },
    GovernanceSource.ZSCALER: {
        "agent_version": ("agent_version", 128), "registration_state": ("registration_state", 16),
        "device_vendor": ("device_vendor", 128), "device_model": ("device_model", 128),
        "last_registration": ("last_registration", 64),
    },
}

PLATFORM_SOURCES = ("crowdstrike", "ivanti", "intune", "zscaler")
REPORTING_FILTERS = tuple(PlatformFilter(source) for source in PLATFORM_SOURCES)

SOURCE_ISO_TIME = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]"
    r"(?:\.[0-9]{1,9})?(?:Z|[+-](?:0[0-9]|1[0-4]):[0-5][0-9])\Z"
)


def bounded_attribute(dialect, key, limit):
    """Project only a top-level JSON string within the untrimmed character limit."""
    if dialect == "postgresql":
        raw = func.jsonb_extract_path(CI.attributes, key)
        value = func.jsonb_extract_path_text(CI.attributes, key)
        valid = func.jsonb_typeof(raw) == "string"
    else:
        path = f'$."{key}"'
        value = func.json_extract(CI.attributes, path)
        # SQLite length(text) stops at NUL; do not accept even a prefix.
        valid = (func.json_type(CI.attributes, path) == "text") & (func.instr(value, func.char(0)) == 0)
    return case((valid & func.length(value).between(1, limit), value))


def bounded_percentage(dialect, key):
    if dialect == "postgresql":
        raw = func.jsonb_extract_path(CI.attributes, key)
        value = func.jsonb_extract_path_text(CI.attributes, key)
        valid = func.jsonb_typeof(raw) == "number"
    else:
        path = f'$."{key}"'
        value = func.json_extract(CI.attributes, path)
        valid = func.json_type(CI.attributes, path).in_(("integer", "real"))
    number = case((valid, cast(value, Numeric)))
    return case((number.between(0, 100), cast(number, Float)))


def source_observation_time(dialect):
    value = case(*(
        (CI.source_system == source.value, bounded_attribute(dialect, NATIVE_KEYS[source][0], 64))
        for source in (GovernanceSource.CROWDSTRIKE, GovernanceSource.IVANTI, GovernanceSource.INTUNE)
    ))
    day = func.substr(value, 1, 10)
    valid = (value.regexp_match(SOURCE_ISO_TIME) & (func.substr(day, 1, 4) > "0001")
             & (func.substr(value, 12, 2) < "24"))
    if dialect == "postgresql":
        valid = valid & func.pg_input_is_valid(value, "timestamp with time zone")
        parsed = cast(value, DateTime(timezone=True))
    else:
        # SQLite can normalize impossible calendar dates instead of rejecting them.
        valid = valid & (func.date(day, "+0 days") == day)
        parsed = func.julianday(value)
    return case((valid, parsed))


def consensus(value):
    return case((func.count(func.distinct(value)) == 1, func.max(value)))


def reported_value(value):
    return case((func.count(func.distinct(value)) > 1, "Multiple values"), else_=func.max(value))


class GovernanceRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def sources(self):
        domain = union_all(*(select(literal(s.value).label("source")) for s in GovernanceSource)).cte()
        active = select(func.count()).where(CI.source_system == domain.c.source, CI.is_active.is_(True))
        audit = SyncRun.source_system == domain.c.source
        success = select(func.max(SyncRun.completed_at)).where(audit, SyncRun.status == "SUCCESS")
        latest = select(SyncRun.status).where(audit).order_by(SyncRun.started_at.desc(), SyncRun.id.desc()).limit(1)
        statement = select(domain.c.source, active.scalar_subquery().label("active_records"),
                           success.scalar_subquery().label("success"), latest.scalar_subquery().label("attempt"))
        return (await self.session.execute(statement)).mappings().all()

    async def records(self, source: GovernanceSource, page: int, page_size: int, *, include_user: bool):
        seen_key, user_key = NATIVE_KEYS[source]
        dialect = self.session.get_bind().dialect.name
        where = (CI.source_system == source.value, CI.is_active.is_(True))
        total = select(func.count().label("total")).select_from(CI).where(*where).subquery()
        details = [
            (bounded_attribute(dialect, key, limit) if include_user else literal(None)).label("detail_" + field)
            for field, (key, limit) in SOURCE_FIELD_KEYS.get(source, {}).items()
        ]
        if source == GovernanceSource.IVANTI:
            details.append((bounded_percentage(dialect, "patch_compliance_pct") if include_user
                            else literal(None)).label("detail_patch_compliance_pct"))
        items = select(
            CI.source_id, CI.name, CI.operating_system.label("os"), CI.serial_number.label("serial"),
            (bounded_attribute(dialect, user_key, 256) if user_key and include_user else literal(None)).label("user"),
            (bounded_attribute(dialect, seen_key, 64) if seen_key else literal(None)).label("last_seen"),
            (bounded_attribute(dialect, "source_hostname", 255)
             if source == GovernanceSource.IVANTI else literal(None)).label("native_name"),
            *details,
        ).where(*where).order_by(CI.source_id).offset((page - 1) * page_size).limit(page_size).subquery()
        # A single statement shares an MVCC snapshot and still returns the count
        # when OFFSET runs beyond the end of the active set.
        statement = select(total.c.total, items).select_from(total.outerjoin(items, true())).order_by(items.c.source_id)
        return (await self.session.execute(statement)).mappings().all()

    async def platform_coverage(self, platform_filter, page, page_size, include_items, include_user,
                                *, filters: MasterCoverageFilters):
        name = func.upper(func.trim(CI.name, " \t\r\n\f\v"))
        dialect = self.session.get_bind().dialect.name
        detail = []
        master_details = include_items and platform_filter == PlatformFilter.all
        # Endpoint-security tools supply device roles and owner details; device managers fill gaps.
        security_source = CI.source_system.in_(("CROWDSTRIKE", "IVANTI"))
        if include_items and platform_filter in REPORTING_FILTERS:
            source = CI.source_system == platform_filter.value.upper()
            seen_key, user_key = NATIVE_KEYS[GovernanceSource(platform_filter.value.upper())]
            observed = bounded_attribute(dialect, seen_key, 64) if seen_key else literal(None)
            detail.append(case((func.count().filter(source) == 1, func.max(observed).filter(source)))
                          .label("last_seen"))
            for col, key in ((CI.operating_system, "os"), (CI.serial_number, "serial"),
                             (bounded_attribute(dialect, user_key, 256) if user_key and include_user else literal(None), "last_signed_in_user"),
                             (bounded_attribute(dialect, "user_email", 256) if include_user else literal(None), "user_email"),
                             (bounded_attribute(dialect, "device_type", 32), "device_type")):
                val = func.nullif(func.trim(col), "")
                detail.append(case((func.count(func.distinct(val)).filter(source) > 1, "Multiple values"),
                                   else_=func.max(val).filter(source)).label(key))
        if filters.device_type or master_details:
            role = bounded_attribute(dialect, "device_type", 32)
            subtype = bounded_attribute(dialect, "workstation_subtype", 32)
            known_role = case((security_source & role.in_(("Workstation", "Server")), role))
            known_subtype = case(((role == "Workstation") & (CI.source_system == "CROWDSTRIKE")
                                  & subtype.in_(("Laptop", "Desktop")), subtype))
            detail.extend([
                consensus(known_role).label("role"),
                consensus(known_subtype).label("subtype"),
            ])
            if master_details:
                detail.extend([
                    reported_value(known_role).label("device_type"),
                    case((consensus(known_role) == "Workstation", reported_value(known_subtype)))
                    .label("workstation_subtype"),
                ])
        if master_details:
            def source_value(source, value):
                selected = case((CI.source_system == source, value))
                return case((func.count(func.distinct(selected)) > 1, "Multiple values"), else_=func.max(selected))

            def native_user(source):
                key = NATIVE_KEYS[GovernanceSource(source)][1]
                return source_value(source, func.nullif(func.trim(bounded_attribute(dialect, key, 256)), ""))

            # Preference: CrowdStrike login, Ivanti login, Intune UPN, then Zscaler registered user.
            master_user = func.coalesce(*(native_user(s) for s in ("CROWDSTRIKE", "IVANTI", "INTUNE", "ZSCALER")))
            detail.append((master_user if include_user else literal(None)).label("last_signed_in_user"))
            for value, key in ((CI.operating_system, "os"), (CI.serial_number, "serial")):
                value = func.nullif(func.trim(value), "")
                detail.append(func.coalesce(reported_value(case((security_source, value))),
                                            reported_value(case((~security_source, value)))).label(key))
            email = func.nullif(func.trim(bounded_attribute(dialect, "user_email", 256)), "")
            detail.append((reported_value(case((security_source, email))) if include_user
                           else literal(None)).label("user_email"))
        if filters.last_seen or master_details:
            now = datetime.now(timezone.utc)
            seen = source_observation_time(dialect)
            ceiling = now if dialect == "postgresql" else func.julianday(now.isoformat())
            eligible = seen <= ceiling
            if platform_filter in REPORTING_FILTERS:
                # A source's reporting list ages by that source's own observation.
                eligible = eligible & (CI.source_system == platform_filter.value.upper())
            observed = func.max(seen).filter(eligible)
            detail.append(observed.label("observed_at"))
            if master_details:
                # Normalize the same observation used by the age filter, not a raw string maximum.
                display_seen = (cast(observed, String) if dialect == "postgresql"
                                else func.strftime("%Y-%m-%dT%H:%M:%fZ", observed))
                detail.append(display_seen.label("last_seen"))
        present = {source: (func.count().filter(CI.source_system == source.upper()) > 0).label(source)
                   for source in PLATFORM_SOURCES}
        groups = select(
            name.label("name"),
            *detail,
            *present.values(),
        ).where(CI.is_active.is_(True), CI.source_system.in_([s.upper() for s in PLATFORM_SOURCES]),
                name != "").group_by(name).cte("platform_names")
        flags = {source: groups.c[source] for source in PLATFORM_SOURCES}
        cs, iv = flags["crowdstrike"], flags["ivanti"]
        conditions = [true() if platform_filter == PlatformFilter.all
                      else ~flags[platform_filter.value.removeprefix("missing_")]
                      if platform_filter.value.startswith("missing_") else flags[platform_filter.value]]
        if filters.platform:
            def only(source):
                return and_(*(flag if key == source else ~flag for key, flag in flags.items()))

            presence = {"both": cs & iv, "all_sources": and_(*flags.values()),
                        **{f"{source}_only": only(source) for source in PLATFORM_SOURCES}}
            conditions.append(or_(*(presence[selection] for selection in filters.platform)))
        if filters.device_type:
            role, subtype = groups.c.role, groups.c.subtype
            types = {"workstation": role == "Workstation", "server": role == "Server",
                     "laptop": (role == "Workstation") & (subtype == "Laptop"),
                     "desktop": (role == "Workstation") & (subtype == "Desktop")}
            conditions.append(or_(*(types[selection] for selection in filters.device_type)))
        if filters.last_seen == "unknown":
            conditions.append(groups.c.observed_at.is_(None))
        elif filters.last_seen:
            days = 30 if filters.last_seen == "over_30" else int(filters.last_seen)
            cutoff = now - timedelta(days=days)
            cutoff_value = cutoff if dialect == "postgresql" else func.julianday(cutoff.isoformat())
            observed = groups.c.observed_at
            conditions.append(observed < cutoff_value if filters.last_seen == "over_30" else observed >= cutoff_value)
        matches = and_(*conditions)
        counts = select(
            func.count().label("names"),
            func.count().filter(cs).label("cs_names"),
            func.count().filter(iv).label("iv_names"),
            func.count().filter(flags["intune"]).label("in_names"),
            func.count().filter(flags["zscaler"]).label("zs_names"),
            func.count().filter(matches).label("total"),
        ).select_from(groups)
        statement = counts
        if include_items:
            summary = counts.subquery()
            items = select(groups).where(matches).order_by(groups.c.name)
            if page_size is not None:
                items = items.offset((page - 1) * page_size).limit(page_size)
            items = items.subquery()
            statement = (select(summary, items).select_from(summary.outerjoin(items, true()))
                         .order_by(items.c.name))
        return (await self.session.execute(statement)).mappings().all()
