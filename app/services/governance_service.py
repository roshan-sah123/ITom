import re
from datetime import datetime, timezone

from app.core.config import settings
from app.repositories.governance_repository import GovernanceRepository, SOURCE_FIELD_KEYS
from app.schemas.governance import GovernanceSource, MasterCoverageFilters


MACHINE_LABEL = re.compile(r"(?:WS|PC|LAPTOP|DESKTOP|SRV|HOST|VM)[-_][0-9A-F]{3,24}", re.I | re.ASCII)
OPAQUE_ID = re.compile(
    r"(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|[0-9]{1,20}|"
    r"(?:id|device|intune|ivanti|falcon|cs|aid)[-_][0-9a-f]{1,32})", re.I | re.ASCII)
ATTEMPT_STATUSES = {"SUCCESS", "FAILED", "PARTIAL", "RUNNING", "SKIPPED"}
SAFE_OS = re.compile(
    r"(?:Windows(?: Server)?|macOS|Mac OS X|iOS|iPadOS|Android|Linux|Ubuntu|Debian|Chrome OS)"
    r"(?: [0-9]{1,5}(?:\.[0-9]{1,5}){0,3})?", re.I | re.ASCII)


def device_time(raw):
    if not isinstance(raw, str) or not 10 < len(raw) <= 64:
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if value.tzinfo is None or value.year == 1:
            return None
        value = value.astimezone(timezone.utc)
        return value.isoformat() if value <= datetime.now(timezone.utc) else None
    except (ValueError, OverflowError):
        return None


def text(value):
    if isinstance(value, str) and value.strip() and value.strip().isprintable():
        return value.strip()
    return None


class GovernanceService:
    def __init__(self, repository: GovernanceRepository):
        self.repo = repository

    async def sources(self):
        by_source = {r["source"]: r for r in await self.repo.sources()}
        sources = []
        for source in GovernanceSource:
            row = by_source[source.value]
            success = row["success"]
            if success and success.tzinfo is None:  # SQLite stores naive UTC.
                success = success.replace(tzinfo=timezone.utc)
            sources.append(dict(source=source, active_records=row["active_records"],
                                last_success_at=device_time(success.isoformat()) if success else None,
                                last_attempt_status=row["attempt"] if row["attempt"] in ATTEMPT_STATUSES else None))
        return {"sources": sources}

    async def records(self, source, page, page_size):
        full = settings.GOVERNANCE_FULL_INVENTORY
        rows = await self.repo.records(source, page, page_size, include_user=full)
        items = []
        for row in rows:
            if row["source_id"] is None:  # count-only row for an empty page
                continue
            name = text(row["native_name"]) or text(row["name"])
            key, serial = text(row["source_id"]), text(row["serial"])
            # The Graph adapter synthesizes this exact label for missing deviceName.
            if source == GovernanceSource.INTUNE and name == f"Device-{row['source_id'][:8]}":
                name = None
            approved = name and MACHINE_LABEL.fullmatch(name)
            os = text(row["os"])
            if not full:
                if os and not SAFE_OS.fullmatch(os):
                    os = None
                serial = ("****" + (serial[-4:] if len(serial) > 4 else "")) if serial and approved else None
                if name and not approved:
                    name = "[withheld]"
                if key and not OPAQUE_ID.fullmatch(key):
                    key = "[withheld]"
            item = dict(name=name, source_id=key, os=os, serial=serial,
                        user=text(row["user"]) if full else None, last_seen=device_time(row["last_seen"]))
            if full:
                details = {field: value for field in SOURCE_FIELD_KEYS.get(source, {})
                           if (value := text(row["detail_" + field])) is not None}
                if source == GovernanceSource.IVANTI and row["detail_patch_compliance_pct"] is not None:
                    details["patch_compliance_pct"] = row["detail_patch_compliance_pct"]
                if details:
                    item["source_fields"] = details
            items.append(item)
        return dict(items=items, total=rows[0]["total"], page=page, page_size=page_size)

    async def platform_coverage(self, platform_filter, page, page_size, include_items,
                                *, filters: MasterCoverageFilters):
        rows = await self.repo.platform_coverage(platform_filter, page, page_size, include_items,
                                                 include_user=settings.GOVERNANCE_FULL_INVENTORY, filters=filters)
        counts = rows[0]
        items = []
        for r in rows:
            if r.get("name") is None:
                continue
            approved = MACHINE_LABEL.fullmatch(r["name"])
            full = settings.GOVERNANCE_FULL_INVENTORY
            item = dict(name=r["name"] if full or approved else "[withheld]",
                        crowdstrike=r["crowdstrike"], ivanti=r["ivanti"], intune=r["intune"], zscaler=r["zscaler"])
            if full and r.get("os"):
                item["os"] = r["os"]
            if seen := device_time(r.get("last_seen")):
                item["last_seen"] = seen
            if full and r.get("last_signed_in_user"):
                item["last_signed_in_user"] = r["last_signed_in_user"]
            if full and r.get("user_email"):
                item["user_email"] = r["user_email"]
            if r.get("device_type") in ("Server", "Workstation", "Multiple values"):
                item["device_type"] = r["device_type"]
            if r.get("workstation_subtype") in ("Laptop", "Desktop", "Multiple values"):
                item["workstation_subtype"] = r["workstation_subtype"]
            if full and r.get("serial"):
                item["serial"] = r["serial"]
            elif approved and r.get("serial"):
                serial = r["serial"]
                item["serial"] = ("Multiple values" if serial == "Multiple values" else
                                  "****" + serial[-4:] if len(serial) > 4 else "****")
            items.append(item)
        return dict(summary=dict(names=counts["names"], crowdstrike=counts["cs_names"], ivanti=counts["iv_names"],
                                 intune=counts["in_names"], zscaler=counts["zs_names"]),
                    total=counts["total"], page=page, page_size=page_size, items=items)
