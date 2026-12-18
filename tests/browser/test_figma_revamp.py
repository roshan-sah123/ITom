"""The exported frontend reads real isolated API data and preserves failure states."""
import csv
from pathlib import Path

import pytest
from tests.factories import make_ci

expect = pytest.importorskip('playwright.sync_api').expect

pytestmark = pytest.mark.browser


@pytest.fixture
async def governance_gap_url(api_environment, session, operator_inventory, monkeypatch, request):
    from fastapi import APIRouter
    from app.api.v1.router import mount_governance
    from app.core.config import settings

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "GOVERNANCE_LOCAL_ENABLED", True)
    monkeypatch.setattr(settings, "GOVERNANCE_FULL_INVENTORY", True)
    routes = APIRouter(prefix="/api/v1")
    mount_governance(routes)
    monkeypatch.setattr(api_environment.router, "routes", [*routes.routes, *api_environment.routes])
    session.add_all([
        make_ci("CROWDSTRIKE", f"WS-GAP-{index:02}", "Unknown", "Unknown") for index in range(26)
    ] + [make_ci("ZSCALER", "WS-GAP-00", "Unknown", "Unknown")])
    await session.commit()
    return request.getfixturevalue("revamp_portal_url")


def test_governance_gap_csv_includes_all_matching_hostnames(governance_gap_url, browser_context):
    page = browser_context.new_page()
    page.goto(f"{governance_gap_url}cyber-governance")
    page.get_by_role("button", name="Zscaler gaps: 28 hostnames").click()
    table = page.get_by_role("table", name="Zscaler gap devices")
    expect(table.locator("tbody tr")).to_have_count(25)
    page.get_by_role("button", name="Next").click()
    expect(table.locator("tbody tr")).to_have_count(3)
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Export inventory").click()
    download = downloaded.value
    assert download.suggested_filename == "zscaler-gaps.csv"
    with download.path().open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file)
        assert next(reader) == ["Hostname", "In CrowdStrike", "In Ivanti", "In Intune", "In Zscaler"]
        rows = list(reader)
        assert len(rows) == 28
        assert {tuple(row) for row in rows} == {
            *((f"WS-GAP-{index:02}", "Yes", "No", "No", "No") for index in range(1, 26)),
            *((f"{status}-LAPTOP", "No", "No", "Yes", "No")
              for status in ("COMPLIANT", "NONCOMPLIANT", "UNASSIGNED")),
        }
    page.close()


@pytest.fixture
async def drilldown_url(revamp_portal_url, session):
    session.add_all([
        make_ci('SOLARWINDS', f'EXTRA-SERVER-{index:02}', 'Up', 'Low' if index == 0 else 'High',
                attributes={'node_category':'Server','cpu_load':95 if index==0 else 10,'memory_used':20})
        for index in range(12)
    ] + [make_ci('INTUNE','MAC-ENDPOINT','Compliant','High',ci_type='macOS',vendor='Apple')])
    await session.commit()
    return revamp_portal_url


@pytest.fixture
async def operations_card_url(revamp_portal_url, session):
    session.add(make_ci('SOLARWINDS', 'TELECOM-DEVICE', 'Warning', 'Medium', attributes={'node_category': 'Telecom'}))
    await session.commit()
    return revamp_portal_url


@pytest.fixture
async def category_variants_url(revamp_portal_url, session):
    session.add_all([
        make_ci('SOLARWINDS', 'VARIANT-UP', 'Up', 'High', attributes={'node_category': ' server '}),
        make_ci('SOLARWINDS', 'VARIANT-DOWN', 'Down', 'Low', attributes={'node_category': 'SERVER'}),
    ])
    await session.commit()
    return revamp_portal_url


def test_category_variants_reconcile_cards_charts_inventory_and_export(category_variants_url, browser_context):
    page = browser_context.new_page()
    page.goto(category_variants_url)
    page.get_by_role('button', name='Operations Analytics', exact=True).click()
    page.get_by_role('button', name='View Servers', exact=True).click()
    expect(page.locator('.analytics-donut strong')).to_have_text('4')
    expect(page.get_by_label('Source category')).to_have_value('__family')
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 4 records')
    page.get_by_role('button', name='Filter Operational status: Down', exact=True).click()
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 1 records')
    expect(page.locator('tbody')).to_contain_text('VARIANT-DOWN')
    page.get_by_role('button', name='View all Health classification records', exact=True).click()
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 4 records')
    with page.expect_download() as download:
        page.get_by_role('button', name='Export CSV', exact=True).click()
    rows = list(csv.DictReader(Path(download.value.path()).read_text(encoding='utf-8-sig').splitlines()))
    assert len(rows) == 4
    assert {'VARIANT-UP', 'VARIANT-DOWN'} <= {row['Node name'] for row in rows}
    page.get_by_label('Source category').select_option(' server ')
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 1 records')
    expect(page.locator('tbody')).to_contain_text('VARIANT-UP')
    page.close()


def test_failed_cmdb_summary_does_not_turn_synced_source_counts_into_zero(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.route('**/api/v1/cmdb/summary', lambda route: route.fulfill(status=503, json={'error': 'Unavailable'}))
    with page.expect_response('**/api/v1/system/freshness') as response:
        page.goto(revamp_portal_url)
    assert response.value.json()['sources']['INTUNE']['last_synchronized_at']
    expect(page.get_by_role('button', name='View Digital Workspace', exact=True)).to_contain_text('3')
    expect(page.get_by_role('button', name='View Operations Analytics', exact=True)).to_contain_text('3')
    expect(page.get_by_role('button', name='View Assets Analytics', exact=True)).to_contain_text('—')
    page.close()


def test_operations_cards_switch_chart_populations(operations_card_url, browser_context):
    page = browser_context.new_page()
    page.goto(operations_card_url)
    page.get_by_role('button', name='Operations Analytics', exact=True).click()
    cards = page.locator('.workspace-kpis .kpi-card')
    expect(cards).to_have_count(5)
    for index, name in enumerate(['Location', 'Total Nodes', 'Network', 'Servers', 'Telecom']):
        expect(cards.nth(index)).to_have_attribute('aria-label', f'View {name}')
    expect(page.get_by_role('button', name='View Location', exact=True)).to_have_attribute('aria-pressed', 'true')
    expect(page.get_by_role('heading', name='SolarWinds inventory hierarchy', exact=True)).to_be_visible()
    page.get_by_role('button', name='View Telecom', exact=True).click()
    expect(page.locator('.analytics-donut strong')).to_have_text('1')
    expect(page.get_by_role('button', name='Filter Health classification: Medium')).to_contain_text('1')
    expect(page.get_by_role('button', name='Filter Operational status: Warning')).to_contain_text('1')
    expect(page.get_by_label('Source category')).to_have_value('Telecom')
    page.get_by_role('button', name='View Total Nodes', exact=True).click()
    expect(page.locator('.analytics-donut strong')).not_to_have_text('1')
    page.close()


def test_summary_and_chart_clicks_filter_reset_paginate_and_export(drilldown_url, browser_context):
    page=browser_context.new_page()
    page.goto(drilldown_url)
    page.get_by_role('button',name='Operations Analytics',exact=True).click()
    page.get_by_role('button',name='View Servers',exact=True).click()
    expect(page.get_by_label('Source category')).to_have_value('Server')
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 14 records')
    page.get_by_label('Rows per page').select_option('10')
    expect(page.locator('tbody tr')).to_have_count(10)
    page.get_by_role('button',name='Next',exact=True).click()
    expect(page.locator('tbody tr')).to_have_count(4)
    page.get_by_role('button',name='Filter Health classification: Low',exact=True).click()
    expect(page.get_by_label('Health tier')).to_have_value('Low')
    expect(page.get_by_label('Source category')).to_have_value('Server')
    expect(page.locator('tbody tr')).to_have_count(2)
    page.get_by_role('button',name='View Total Nodes',exact=True).click()
    page.get_by_role('button',name='Filter Operational status: Down',exact=True).click()
    expect(page.get_by_label('Filter status')).to_have_value('Down')
    expect(page.get_by_label('Health tier')).to_have_value('')
    expect(page.locator('tbody tr')).to_have_count(1)
    expect(page.locator('tbody')).to_contain_text('DOWN-SWITCH')
    page.get_by_role('searchbox',name='Search SolarWinds node inventory').fill('no-such-node')
    expect(page.locator('.empty-state')).to_contain_text('No records match')
    page.get_by_role('button',name='View Network',exact=True).click()
    expect(page.get_by_label('Source category')).to_have_value('Network')
    expect(page.get_by_role('searchbox',name='Search SolarWinds node inventory')).to_have_value('')
    expect(page.locator('tbody tr')).to_have_count(1)
    with page.expect_download() as download:
        page.get_by_role('button',name='Export CSV',exact=True).click()
    rows=list(csv.DictReader(Path(download.value.path()).read_text(encoding='utf-8-sig').splitlines()))
    assert len(rows)==1 and rows[0]['Node name']=='DOWN-SWITCH'
    page.get_by_role('button',name='Clear filters',exact=True).click()
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 15 records')
    page.close()


def test_group_card_and_endpoint_charts_open_matching_data(revamp_groups_url,browser_context):
    page=browser_context.new_page()
    group_fixture = {'data': {'data_available': True, 'items': [{
        'group': {'group_id': 7, 'name': 'Test Site', 'status': 'Up'}, 'total_devices': 3,
        'server_count': 1, 'network_count': 2, 'site_score': {'value': 100, 'status': 'healthy'},
        'status_breakdown': {'Up': 3}, 'components': {'node_status': {'value': 100, 'denominator': 3, 'usable': True}}
    }]}}
    page.route('**/api/v1/solarwinds/groups/overview', lambda route: route.fulfill(json=group_fixture))
    page.goto(revamp_groups_url)
    page.get_by_role('button',name='Operations Analytics',exact=True).click()
    page.get_by_role('button',name='View Location',exact=True).click()
    expect(page.get_by_role('heading',name='SolarWinds inventory hierarchy',exact=True)).to_be_visible()
    expect(page.get_by_role('heading',name='SolarWinds site scores')).to_have_count(0)
    expect(page.locator('.analytics-grid')).to_have_count(0)
    page.get_by_role('button',name='Digital Workspace',exact=True).click()
    page.get_by_role('button',name='Filter Operating system fleet: Windows',exact=True).click()
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 3 records')
    page.get_by_role('button',name='Filter Device compliance policy: NonCompliant',exact=True).click()
    expect(page.locator('tbody tr')).to_have_count(1)
    expect(page.locator('tbody')).to_contain_text('NONCOMPLIANT-LAPTOP')
    page.close()


def test_geographic_location_matches_show_source_evidence_and_filter(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.goto(revamp_portal_url)
    page.get_by_role('button', name='View Operations Analytics').click()
    page.get_by_role('button', name='View Total Nodes', exact=True).click()
    page.locator('.location-matches > summary').click()
    report = page.locator('.location-matches')
    expect(report.locator('tbody tr')).to_have_count(1)
    expect(report.locator('tbody')).to_contain_text('Pune')
    expect(report.locator('tbody')).to_contain_text('City')
    expect(report.locator('.table-footer')).to_contain_text('1 matched / 1 named Intune locations')
    page.get_by_label('Location match status').select_option('unmatched')
    expect(report.locator('tbody tr')).to_have_count(0)
    expect(report.locator('.empty-state')).to_contain_text('No locations match')
    page.get_by_label('Location match status').select_option('')
    page.get_by_role('searchbox', name='Search cross-source locations').fill('Pune')
    expect(report.locator('tbody tr')).to_have_count(1)
    with page.expect_download() as download:
        page.get_by_role('button', name='Export location matches', exact=True).click()
    rows = list(csv.DictReader(Path(download.value.path()).read_text(encoding='utf-8-sig').splitlines()))
    assert len(rows) == 1 and rows[0]['Intune location'] == 'Pune'
    assert rows[0]['SolarWinds nodes'] == '2'
    page.close()


def test_snapshot_refreshes_only_once_every_ten_minutes(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.clock.install()
    requests = []
    page.on('request', lambda request: requests.append(request.url)
            if request.url.endswith('/api/v1/solarwinds/summary') else None)
    page.goto(revamp_portal_url)
    expect(page.locator('.freshness').first).not_to_contain_text('Loading snapshot')
    assert len(requests) == 1

    page.evaluate('''() => {
        for (let cycle = 0; cycle < 3; cycle++) {
            Object.defineProperty(document, 'hidden', {configurable: true, value: true});
            document.dispatchEvent(new Event('visibilitychange'));
            Object.defineProperty(document, 'hidden', {configurable: true, value: false});
            document.dispatchEvent(new Event('visibilitychange'));
        }
    }''')
    page.clock.run_for(100)
    assert len(requests) == 1
    # Allow time spent loading the app before this assertion; the installed
    # clock advances during page startup as well as explicit fast-forwards.
    page.clock.fast_forward(590_000)
    assert len(requests) == 1
    with page.expect_request('**/api/v1/solarwinds/summary'):
        page.clock.fast_forward(10_000)
    expect(page.locator('.freshness').first).not_to_contain_text('Loading snapshot')
    assert len(requests) == 2
    with page.expect_request('**/api/v1/solarwinds/summary'):
        page.clock.fast_forward(600_000)
    expect(page.locator('.freshness').first).not_to_contain_text('Loading snapshot')
    assert len(requests) == 3
    page.close()


def test_selected_card_refreshes_current_rows_without_losing_filter(drilldown_url, browser_context):
    page = browser_context.new_page()
    page.clock.install()
    page.goto(drilldown_url)
    page.get_by_role('button', name='Operations Analytics', exact=True).click()
    page.get_by_role('button', name='View Servers', exact=True).press('Enter')
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 14 records')

    def updated_inventory(route):
        response = route.fetch()
        data = response.json()
        row = {**data['items'][0], 'id': '00000000-0000-0000-0000-000000000001', 'name': 'UPDATED-SERVER'}
        data['items'].append(row)
        data['total'] += 1
        route.fulfill(response=response, json=data)

    def updated_summary(route):
        response = route.fetch()
        data = response.json()
        data['metrics']['server_nodes_count'] += 1
        data['metrics']['total_nodes'] += 1
        next(row for row in data['source_categories'] if row['value'] == 'Server')['count'] += 1
        route.fulfill(response=response, json=data)

    page.route('**/api/v1/solarwinds/nodes?*category=Server*', updated_inventory)
    page.route('**/api/v1/solarwinds/summary', updated_summary)
    page.clock.fast_forward(600_000)
    expect(page.get_by_label('Source category')).to_have_value('Server')
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 15 records')
    expect(page.locator('tbody')).to_contain_text('UPDATED-SERVER')
    expect(page.get_by_role('button', name='View Servers', exact=True)).to_contain_text('15')
    page.get_by_role('button', name='Reload snapshot', exact=True).click()
    expect(page.get_by_label('Source category')).to_have_value('Server')
    expect(page.locator('.inventory-panel .table-footer')).to_contain_text('of 15 records')
    page.close()


def test_only_current_ui_navigation_is_exposed(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.goto(revamp_portal_url)
    expect(page.get_by_role('heading', name='Operations overview')).to_be_visible()
    expect(page.get_by_role('link', name='Existing portal')).to_have_count(0)
    expect(page.get_by_role('button', name='Open existing portal')).to_have_count(0)
    page.get_by_role('button', name='Open Knowledge Center', exact=True).click()
    expect(page.get_by_role('heading', name='Knowledge workspace', exact=True)).to_be_visible()
    page.get_by_role('button', name='Help & support', exact=True).click()
    expect(page.get_by_role('heading', name='Knowledge workspace', exact=True)).to_be_visible()
    page.close()


@pytest.fixture
async def revamp_inventory_url(revamp_portal_url, session):
    session.add_all([
        make_ci('INTUNE', f'NOIDA-EXPORT-{i:02}', 'Compliant', 'High',
                location_id='noida', location_resolution='mapped')
        for i in range(12)
    ])
    await session.commit()
    return revamp_portal_url


def test_inventory_filters_pagination_complete_csv_and_details(revamp_inventory_url, browser_context):
    page = browser_context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(revamp_inventory_url)
    page.get_by_role('button', name='Digital Workspace', exact=True).click()
    expect(page.get_by_role('heading', name='Digital employee experience')).to_be_visible()
    expect(page.locator('tbody tr')).to_have_count(15)
    page.get_by_label('Reporting location').select_option('noida')
    page.get_by_label('Rows per page').select_option('10')
    expect(page.locator('tbody tr')).to_have_count(10)
    expect(page.locator('.table-footer')).to_contain_text('of 12 records')
    page.get_by_role('button', name='Next', exact=True).click()
    expect(page.locator('tbody tr')).to_have_count(2)
    with page.expect_download() as download:
        page.get_by_role('button', name='Export CSV').click()
    rows = list(csv.DictReader(Path(download.value.path()).read_text(encoding='utf-8-sig').splitlines()))
    assert len(rows) == 12
    assert {row['Reporting location'] for row in rows} == {'Noida'}
    page.get_by_label('Reporting location').select_option('pune')
    page.get_by_label('Filter status').select_option('NonCompliant')
    expect(page.locator('tbody tr')).to_have_count(1)
    expect(page.locator('tbody')).to_contain_text('NONCOMPLIANT-LAPTOP')
    trigger = page.get_by_role('button', name='Inspect NONCOMPLIANT-LAPTOP', exact=True)
    trigger.click()
    expect(page.get_by_role('dialog')).to_be_visible()
    expect(page.get_by_role('dialog')).to_contain_text('Last synchronized')
    expect(page.get_by_role('dialog')).to_contain_text('No status changes recorded')
    page.keyboard.press('Escape')
    expect(page.get_by_role('dialog')).to_have_count(0)
    expect(trigger).to_be_focused()
    assert not errors
    page.close()


def test_errors_empty_recovery_and_unsupported_workspaces(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.route('**/api/v1/intune/devices?*', lambda route: route.fulfill(status=503, json={'error': 'Unavailable'}))
    page.goto(revamp_portal_url)
    page.get_by_role('button', name='Digital Workspace', exact=True).click()
    expect(page.get_by_role('alert')).to_contain_text('Data unavailable (HTTP 503)')
    expect(page.locator('.empty-state')).not_to_contain_text('No records match')
    page.unroute('**/api/v1/intune/devices?*')
    page.get_by_role('button', name='Retry', exact=True).click()
    expect(page.locator('tbody tr')).to_have_count(3)
    page.get_by_role('searchbox', name='Search Managed endpoint inventory').fill('absent-device')
    expect(page.locator('.empty-state')).to_contain_text('No records match')
    page.get_by_role('button', name='Knowledge Center', exact=True).click()
    expect(page.get_by_role('heading', name='Knowledge workspace', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Add content')).to_be_visible()
    expect(page.locator('main')).not_to_contain_text('248')
    page.get_by_role('button', name='Automations', exact=True).click()
    expect(page.locator('main')).not_to_contain_text('TechAdmin')
    expect(page.locator('a[href*="techadmin"]')).to_have_count(0)
    expect(page.get_by_role('heading', name='Source synchronization history')).to_be_visible()
    expect(page.locator('tbody tr')).to_have_count(2)
    page.close()


@pytest.fixture
async def revamp_groups_url(revamp_portal_url, session):
    from app.models.solarwinds_group import SolarWindsGroup, SolarWindsGroupMember
    from tests.factories import make_run
    session.add(SolarWindsGroup(group_id=10, name='BOCBA(Bolivia,Cochabamba-Encora)', status_code=14, status='Critical'))
    devices = [make_ci('SOLARWINDS', f'Device {i}', 'Up', 'High', attributes={'node_category': 'Server'}) for i in [1, 2]]
    session.add_all(devices)
    await session.flush()
    session.add_all([SolarWindsGroupMember(group_id=10, member_entity_type='Orion.Nodes', member_id=i, ci_id=device.id) for i, device in enumerate(devices, 1)])
    session.add(make_run('SOLARWINDS', groups_extracted=1, memberships_extracted=2))
    await session.commit()
    return revamp_portal_url


def test_location_hierarchy_expands_source_groups_and_opens_inventory(revamp_groups_url, browser_context):
    page = browser_context.new_page()
    page.route('**/api/v1/solarwinds/groups/10/members', lambda route: route.fulfill(json={'data': {'data_available': True, 'items': [{'kind': 'group', 'group_id': 11, 'name': 'BOCBATEL (Telecom Infra)', 'status': 'Warning', 'has_members': False}]}}))
    page.goto(revamp_groups_url)
    page.get_by_role('button', name='Operations Analytics', exact=True).click()
    page.get_by_role('button', name='View Location', exact=True).click()
    page.get_by_role('button', name='Expand BOCBA(Bolivia,Cochabamba-Encora)').click()
    expect(page.get_by_role('button', name='Open group BOCBATEL (Telecom Infra)')).to_be_visible()
    expect(page.locator('.location-tree__status--warning')).to_have_text('Warning')
    page.get_by_role('button', name='Open group BOCBA(Bolivia,Cochabamba-Encora)').click()
    expect(page.locator('.inventory-panel')).to_contain_text('Device 1')
    page.get_by_role('button', name='Back to hierarchy').click()
    expect(page.get_by_role('button', name='Open group BOCBATEL (Telecom Infra)')).to_be_visible()
    page.get_by_role('button', name='Collapse BOCBA(Bolivia,Cochabamba-Encora)').click()
    expect(page.get_by_role('button', name='Open group BOCBATEL (Telecom Infra)')).to_have_count(0)
    page.close()


def test_location_inventory_lists_group_devices_and_returns_to_scores(revamp_groups_url, browser_context):
    page = browser_context.new_page()
    page.goto(revamp_groups_url)
    page.get_by_role('button', name='Operations Analytics', exact=True).click()
    page.get_by_role('button', name='View Location', exact=True).click()
    page.get_by_role('button', name='Open group BOCBA(Bolivia,Cochabamba-Encora)').click()
    expect(page.locator('.inventory-panel')).to_contain_text('Device 1')
    expect(page.locator('.inventory-panel')).to_contain_text('Device 2')
    page.get_by_role('button', name='Back to hierarchy').click()
    expect(page.get_by_role('heading', name='SolarWinds inventory hierarchy')).to_be_visible()
    page.close()


def test_summary_failures_are_unavailable_and_global_search_preserves_custom_assets(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.route('**/api/v1/intune/summary', lambda route: route.fulfill(status=503, json={'error': 'Unavailable'}))
    page.goto(revamp_portal_url)
    expect(page.locator('.data-notice')).to_contain_text('intune')
    expect(page.locator('.kpi-card').first).to_contain_text('—')
    expect(page.locator('.freshness')).to_contain_text('UNAVAILABLE')
    page.get_by_role('searchbox', name='Search configuration items, devices, or sites').fill('HEALTHY-SERVER')
    page.get_by_role('searchbox', name='Search configuration items, devices, or sites').press('Enter')
    expect(page.get_by_role('heading', name='Assets Analytics')).to_be_visible()
    expect(page.get_by_role('region', name='Asset inventory summary').get_by_role('button')).to_have_count(3)
    for category in ['Servers', 'Network devices', 'Telecom']:
        expect(page.get_by_role('button', name=f'Open {category} inventory')).to_be_visible()
    expect(page.locator('.inventory-panel')).to_have_count(0)
    page.close()


def test_source_updates_refresh_after_ten_minutes_not_before(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.clock.install()
    page.goto(revamp_portal_url)
    expect(page.locator('.kpi-card').first).to_contain_text('3')
    summary_reads = []

    def updated_summary(route):
        summary_reads.append(route.request.url)
        route.fulfill(json={
            'metrics': {'total_managed_devices': 120, 'compliant_devices': 100, 'noncompliant_devices': 20},
            'decision_metrics': {'confirmed_compliance': {'value': 83.33}},
            'status_breakdown': {'Compliant': 100, 'NonCompliant': 20},
            'os_distribution': {'Windows': 120},
        })

    page.route('**/api/v1/intune/summary', updated_summary)
    page.clock.fast_forward(540_000)
    page.wait_for_load_state('networkidle')
    assert not summary_reads
    expect(page.locator('.kpi-card').first).to_contain_text('3')
    page.clock.fast_forward(60_000)
    expect(page.locator('.kpi-card').first).to_contain_text('120')
    expect(page.locator('.kpi-card').first).to_contain_text('100 compliant')
    assert len(summary_reads) == 1
    page.close()


@pytest.mark.parametrize('width', [320, 390, 768, 1024, 1440])
def test_layout_and_navigation_at_supported_widths(revamp_portal_url, browser_context, width):
    page = browser_context.new_page()
    page.set_viewport_size({'width': width, 'height': 900})
    page.goto(revamp_portal_url)
    page.get_by_role('button', name='Digital Workspace', exact=True).click()
    expect(page.locator('tbody tr')).to_have_count(3)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 2'), page.evaluate('''() =>
        JSON.stringify({vw: innerWidth, doc: document.documentElement.scrollWidth, boxes:
          [...document.querySelectorAll('main, .app-shell, .navigation, .navigation__inner, .drilldown-target, .inventory-panel, .table-wrap, .analytics-grid')]
                    .map(el => ({class: el.className, client: el.clientWidth, scroll: el.scrollWidth, overflow: getComputedStyle(el).overflowX, right: el.getBoundingClientRect().right})),
                    escaping: [...document.querySelectorAll('.inventory-panel *')]
                    .filter(el => el.getBoundingClientRect().right > innerWidth && !el.closest('.table-wrap'))
                    .map(el => ({tag: el.tagName, class: el.className, width: el.getBoundingClientRect().width, right: el.getBoundingClientRect().right, position: getComputedStyle(el).position}))})''')
    page.get_by_role('button', name='Knowledge Center', exact=True).click()
    expect(page.get_by_role('heading', name='Knowledge workspace', exact=True)).to_be_visible()
    page.close()


def test_dashboard_renders_ready_sources_while_optional_report_is_pending(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.add_init_script('''
      const realFetch = window.fetch.bind(window);
      window.fetch = (url, options) => String(url).includes('/locations/matches')
        ? new Promise(() => {}) : realFetch(url, options);
    ''')
    page.goto(revamp_portal_url)
    endpoint_card = page.get_by_role('button', name='View Digital Workspace')
    expect(endpoint_card).to_be_enabled(timeout=15000)
    expect(endpoint_card).to_contain_text('3')
    expect(page.locator('.location-matches')).to_have_count(0)
    expect(endpoint_card).not_to_contain_text('Last successful ingestion:')
    page.close()


def test_source_failure_does_not_hide_other_source(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.route('**/api/v1/solarwinds/summary', lambda route: route.abort())
    page.goto(revamp_portal_url)
    endpoint_card = page.get_by_role('button', name='View Digital Workspace')
    solar_card = page.get_by_role('button', name='View Operations Analytics')
    expect(endpoint_card).to_be_enabled(timeout=15000)
    expect(endpoint_card).to_contain_text('3')
    expect(solar_card).to_be_enabled()
    expect(solar_card).to_contain_text('Unavailable')
    expect(page.get_by_role('alert')).to_contain_text('solarwinds')
    page.close()


def test_home_workspace_tiles_and_attention(revamp_portal_url, browser_context):
    page = browser_context.new_page()
    page.goto(revamp_portal_url)
    for label in ['Digital Workspace', 'Operations Analytics', 'Assets Analytics', 'Knowledge Center']:
        expect(page.get_by_role('button', name=f'View {label}')).to_be_visible()
    expect(page.get_by_role('heading', name='Needs attention')).to_be_visible()
    expect(page.get_by_role('heading', name='SolarWinds group status')).to_have_count(0)
    expect(page.get_by_role('heading', name='Location and network health')).to_have_count(0)
    page.get_by_role('button', name='View Knowledge Center').click()
    expect(page.get_by_role('heading', name='Knowledge workspace', exact=True)).to_be_visible()
    page.close()
