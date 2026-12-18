import re
from urllib.parse import parse_qs, urlparse

import pytest

expect = pytest.importorskip("playwright.sync_api").expect
pytestmark = pytest.mark.browser


def test_reporting_and_gap_links_open_filterable_endpoint_inventory(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.set_viewport_size({"width": 1280, "height": 900})
    page.route("**/api/v1/modules/access", lambda route: route.fulfill(json={"authorized": True, "local": True}))
    summary = {"names": 40, "crowdstrike": 12, "ivanti": 30, "intune": 25, "zscaler": 18}
    reads, exports = [], []

    def coverage(route):
        query = parse_qs(urlparse(route.request.url).query)
        reads.append(query)
        scope = query["filter"][0]
        missing = scope.removeprefix("missing_") if scope.startswith("missing_") else None
        flags = {source: source != missing for source in ("crowdstrike", "ivanti", "intune", "zscaler")}
        if missing is None and scope != "all":
            flags = {source: source in (scope, "intune") for source in flags}
        item = {"name": f"HOST-{scope}", **flags}
        if missing is None:
            item.update(os="Windows 11", device_type="Server", last_signed_in_user="a.user",
                        last_seen="2026-01-01T09:00:00+00:00")
        return route.fulfill(json={"summary": summary, "total": 7, "page": int(query["page"][0]), "page_size": 25,
                                   "items": [item] if query["include_items"] == ["true"] else []})

    def export(route):
        exports.append(parse_qs(urlparse(route.request.url).query))
        return route.fulfill(json={"total": 0, "items": []})

    page.route("**/api/v1/governance/platform-coverage?*", coverage)
    page.route("**/api/v1/governance/platform-coverage-export?*", export)
    page.goto(f"{revamp_portal_url}cyber-governance")
    table = page.get_by_role("table", name="Platform coverage")
    for source in ("CrowdStrike", "Ivanti", "Intune", "Zscaler"):
        expect(page.get_by_role("heading", name=source, exact=True)).to_be_visible()
        expect(table.get_by_role("rowheader", name=re.compile(f"^{source}"))).to_be_visible()
    expect(table.get_by_role("button", name="Intune gaps: 15 hostnames")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile(r"^Zscaler coverage: 45\.0%")).first).to_be_visible()
    linked = page.get_by_role("region", name="CrowdStrike gaps")
    expect(linked.get_by_text("Observed in 3 other tools")).to_be_visible()
    expect(linked.get_by_text("CrowdStrike · Not observed", exact=True)).to_be_visible()

    gap = table.get_by_role("button", name=re.compile("^Intune gaps:"))
    gap.click()
    expect(page.get_by_role("heading", name="Intune gap devices")).to_be_focused()
    inventory = page.get_by_role("table", name="Intune gap devices")
    expect(inventory.get_by_role("columnheader")).to_have_text(["Hostname", "Reported by", "Not reported by"])
    expect(inventory.get_by_role("cell", name="Intune", exact=True)).to_be_visible()
    assert reads[-1] == {"filter": ["missing_intune"], "include_items": ["true"], "page": ["1"], "page_size": ["25"]}

    page.get_by_role("button", name=re.compile("^Platform")).click()
    expect(page.get_by_role("checkbox", name="Intune only")).to_have_count(0)
    expect(page.get_by_role("checkbox", name="All 4 sources")).to_have_count(0)
    page.get_by_role("checkbox", name="CrowdStrike and Ivanti").check()
    page.keyboard.press("Escape")
    page.get_by_role("button", name=re.compile("^Device type")).click()
    page.get_by_role("checkbox", name="Server").check()
    expect(page.get_by_role("checkbox", name="VM")).to_be_disabled()
    page.keyboard.press("Escape")
    page.get_by_label("Last seen").select_option("5")
    expect(page.get_by_text("Filtered results")).to_be_visible()
    assert reads[-1]["filter"] == ["missing_intune"] and reads[-1]["platform"] == ["both"]
    assert reads[-1]["device_type"] == ["server"] and reads[-1]["last_seen"] == ["5"]
    page.get_by_role("button", name="Export inventory").click()
    expect(page.get_by_role("button", name="Export inventory")).to_be_enabled()
    assert exports[-1]["filter"] == ["missing_intune"] and exports[-1]["platform"] == ["both"]

    page.get_by_role("button", name="Back to summary").click()
    expect(gap).to_be_focused()
    expect(page.get_by_role("region", name="Intune gaps")).to_be_visible()

    table.get_by_role("button", name=re.compile("^Zscaler reporting:")).click()
    expect(page.get_by_role("heading", name="Zscaler reporting devices")).to_be_focused()
    assert reads[-1]["filter"] == ["zscaler"] and "platform" not in reads[-1]
    reporting = page.get_by_role("table", name="Zscaler reporting devices")
    expect(reporting.get_by_text("a.user")).to_be_visible()
    expect(reporting.get_by_text("Zscaler", exact=True)).to_be_visible()
    expect(reporting.get_by_text("Intune", exact=True)).to_be_visible()
    page.get_by_role("button", name=re.compile("^Platform")).click()
    expect(page.get_by_role("checkbox", name="CrowdStrike and Ivanti")).to_have_count(0)
    page.get_by_role("checkbox", name="All 4 sources").check()
    assert reads[-1]["platform"] == ["all_sources"]
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_failed_summary_keeps_layout_without_inventing_counts(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.route("**/api/v1/modules/access", lambda route: route.fulfill(json={"authorized": True, "local": True}))
    page.route("**/api/v1/governance/platform-coverage?*", lambda route: route.fulfill(status=503, json={}))
    page.goto(f"{revamp_portal_url}cyber-governance")
    expect(page.get_by_role("alert")).to_contain_text("temporarily unavailable")
    expect(page.get_by_role("heading", name="Master data")).to_be_visible()
    expect(page.get_by_role("table", name="Platform coverage")).to_be_visible()
    expect(page.get_by_text("Unavailable", exact=True)).to_have_count(21)
    expect(page.get_by_role("region", name="CrowdStrike gaps")).to_have_count(0)
    expect(page.get_by_role("button", name="Export summary")).to_be_disabled()
