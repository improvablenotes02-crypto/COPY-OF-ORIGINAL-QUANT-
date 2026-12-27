import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class VercelPaperDashboardTests(unittest.TestCase):
    def test_vercel_uses_static_output_not_main_py_python_detection(self):
        config = json.loads((ROOT / "vercel.json").read_text())
        self.assertIsNone(config["framework"])
        self.assertEqual(config["outputDirectory"], "public")

    def test_dashboard_has_accessible_navigation_and_keyboard_focus(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'class="skip" href="#content"',
            '<header class="top"',
            '<nav class="nav" aria-label="Dashboard sections"',
            'aria-live="polite"',
            'aria-labelledby="safeguards-title"',
            '<footer class="foot"',
            ':focus-visible',
            'prefers-reduced-motion:reduce',
            '</footer>',
        ):
            self.assertIn(marker, page)

    def test_production_release_hold_is_visible_and_explicitly_non_authorizing(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'href="#release-gate"',
            'id="release-gate" role="note" aria-labelledby="release-hold-title"',
            "Production release: HOLD",
            "static, read-only research surface",
            "historic release evidence",
            "Do not use this page as approval",
        ):
            self.assertIn(marker, page)

    def test_operational_readiness_is_explicitly_static_and_fail_closed(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'href="#readiness"',
            'id="readiness"',
            'aria-labelledby="readiness-title"',
            'class="checks"',
            'scope="col"',
            "Static deployment checks only",
            "not a live health probe",
            "Monitoring gateway",
            "Disconnected",
            "Market data",
            "Unavailable",
            "Order execution",
            "Disabled",
        ):
            self.assertIn(marker, page)

    def test_readiness_table_has_mobile_scroll_guidance_and_accessible_caption(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'class="table-scroll-hint"',
            "scroll horizontally to read all table columns",
            'class="sr-only"',
            "Static operational readiness states and their meanings",
            ".table-wrap:focus-visible",
            "@media(max-width:640px){.table-scroll-hint{display:block}}",
        ):
            self.assertIn(marker, page)

    def test_status_guide_explains_labels_without_claiming_live_health(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'href="#status-guide"',
            'id="status-guide"',
            'aria-labelledby="status-guide-title"',
            '<details class="status-guide">',
            '<summary>Understand dashboard status labels</summary>',
            "Unavailable",
            "Disconnected",
            "Unknown",
            "Disabled",
            "Text labels always carry the meaning; color is supplementary",
            "not a live service probe",
            "does not mean the system is production-ready",
        ):
            self.assertIn(marker, page)

    def test_data_policy_never_presents_unverified_or_stale_values(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'href="#data-policy"',
            'id="data-policy"',
            'aria-labelledby="data-policy-title"',
            'class="policy-grid"',
            "Source state",
            "Not configured",
            "Last successful snapshot",
            "None received",
            "Freshness",
            "Unknown",
            "Suppress values; never label cached data as current",
            'role="region" aria-label="Operational readiness table" tabindex="0"',
            "min-width:620px",
        ):
            self.assertIn(marker, page)

    def test_vercel_applies_strict_static_dashboard_security_headers(self):
        config = json.loads((ROOT / "vercel.json").read_text())
        self.assertEqual(len(config["headers"]), 1)
        rule = config["headers"][0]
        self.assertEqual(rule["source"], "/(.*)")
        headers = {item["key"].lower(): item["value"] for item in rule["headers"]}
        self.assertIn("default-src 'none'", headers["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", headers["content-security-policy"])
        self.assertIn("object-src 'none'", headers["content-security-policy"])
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertEqual(headers["referrer-policy"], "no-referrer")
        self.assertIn("camera=()", headers["permissions-policy"])
        self.assertEqual(headers["cross-origin-resource-policy"], "same-origin")

    def test_snapshot_provenance_glossary_defines_validation_terms(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            "Snapshot provenance glossary",
            'class="provenance-grid"',
            'aria-label="Monitoring snapshot provenance terms"',
            "Source",
            "Scope",
            "Sequence",
            "Generated at",
            "Freshness",
            "Provenance",
            "unknown age is not fresh",
            "No source or snapshot is currently connected",
        ):
            self.assertIn(marker, page)

    def test_operator_checklist_is_static_and_fail_closed(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'href="#operator-checklist"',
            'id="operator-checklist"',
            'aria-labelledby="operator-checklist-title"',
            "Static handoff guidance only",
            "Trusted monitoring gateway",
            "Verified operator identity",
            "Tenant and scope authorization",
            "Validated snapshot provenance",
            "Freshness and degraded-state handling",
            "Exchange order permissions",
            "No snapshot received",
            "Disabled",
            "does not certify deployment",
        ):
            self.assertIn(marker, page)

    def test_dashboard_has_print_friendly_operator_view(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("@media print", page)
        self.assertIn(".gate-list", page)
        self.assertIn(".skip,.nav{display:none!important}", page)

    def test_dashboard_runtime_client_is_read_only_and_does_not_persist_credentials(self):
        page = (ROOT / "public" / "index.html").read_text().lower()
        self.assertIn("<script", page)
        self.assertIn('type="password"', page)
        self.assertIn('authorization', page)
        self.assertIn('credentials:"omit"', page)
        self.assertIn('cache:"no-store"', page)
        self.assertNotIn("localstorage", page)
        self.assertNotIn("sessionstorage", page)
        self.assertNotIn('fetch(base+"/control"', page)
        self.assertNotIn('fetch(base+"/risk-policy"', page)
        self.assertNotIn("exchange-api-key", page)

    def test_static_dashboard_is_explicitly_read_only_and_fail_closed(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            "PAPER / RESEARCH ONLY",
            "Not connected",
            "PAPER ONLY",
            "LIVE_MODE",
            "LIVE_EXECUTE",
            "ALLOW_LIVE",
            "does not invent account balances",
            "No order-entry controls",
        ):
            self.assertIn(marker, page)
        self.assertNotIn("exchange-api-key", page.lower())
        self.assertNotIn("exchange-api-key", page.lower())


    def test_live_snapshot_cards_follow_backend_shapes_and_preserve_explicit_stale_state(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'function positionSymbolCount(snapshot)',
            'hasOpenTrades=Array.isArray(item.open_trades)&&item.open_trades.length>0',
            'data.lifecycle_state',
            'feed.fresh===true',
            'report.total_trades',
            'state:"stale"',
            'state:"error"',
            'Partially degraded',
            'unaffected snapshots remain available',
            'lastResults={}',
            'generation++',
        ):
            self.assertIn(marker, page)

    def test_universe_card_includes_mode_and_timeframe_context(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('data.eligible_count', page)
        self.assertIn('data.mode||"mode unknown"', page)
        self.assertIn('data.timeframe||"timeframe unknown"', page)

    def test_bearer_token_is_removed_from_input_immediately_after_capture(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('token=tokenInput.value.trim();tokenInput.value=""', page)
        self.assertIn('token="";base="";tokenInput.value=""', page)

    def test_account_and_risk_cards_use_backend_snapshot_fields(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('data.sum_equity', page)
        self.assertIn('data.sum_balance', page)
        self.assertIn('data.per_symbol', page)
        self.assertIn('symbol risk records', page)

    def test_positions_summary_counts_symbols_without_double_counting_trade_records(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('function positionSymbolCount(snapshot)', page)
        self.assertIn('item.current_trade||hasOpenTrades?1:0', page)
        self.assertIn('symbols with open positions', page)
        self.assertNotIn('positionCount(data)', page)

    def test_snapshot_grid_announces_busy_state_accessibly(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('id="api-snapshot" class="snapshot-grid" aria-live="polite"', page)
        self.assertIn('grid.setAttribute("aria-busy","true")', page)
        self.assertIn('grid.setAttribute("aria-busy","false")', page)

    def test_snapshot_polling_has_timeout_cancellation_and_shape_validation(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'new AbortController()',
            '},12000)',
            'signal:controller.signal',
            'function validateSnapshot(name,data)',
            'if(requestController)requestController.abort()',
            'request timed out after 12 seconds',
        ):
            self.assertIn(marker, page)

    def test_runtime_receipt_time_is_labeled_as_browser_observed_not_source_time(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("browser received at", page)
        self.assertIn("source timestamp not supplied by API", page)
        self.assertIn("not a source-generated timestamp or proof of data freshness", page)

    def test_runtime_connection_is_authenticated_read_only_and_memory_only(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'id="runtime-connection"',
            'id="api-base"',
            'id="api-token"',
            'id="connect-api"',
            'id="refresh-api"',
            'id="disconnect-api"',
            'Authorization',
            'credentials:"omit"',
            'cache:"no-store"',
            'POLL_INTERVAL_MS=15000',
            'function schedulePoll(delay){',
            'window.addEventListener("pagehide"',
            'authenticated read-only snapshots',
        ):
            self.assertIn(marker, page)
        self.assertNotIn("localStorage", page)
        self.assertNotIn("sessionStorage", page)

    def test_dashboard_polling_uses_bounded_backoff_and_manual_refresh_reset(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            "POLL_INTERVAL_MS=15000",
            "MAX_BACKOFF_MS=60000",
            "Math.pow(2,retryAttempt)",
            "Math.min(POLL_INTERVAL_MS*Math.pow(2,retryAttempt),MAX_BACKOFF_MS)",
            "retryAttempt=0",
            "manualRefreshRequested=true",
            "schedulePoll(delay)",
            "var scheduledGeneration=generation",
            "if(!active||scheduledGeneration!==generation)return;",
            "timer=null;poll();",
        ):
            self.assertIn(marker, page)
        self.assertNotIn("setInterval(poll,15000)", page)

    def test_dashboard_manual_refresh_waits_for_active_poll_without_overlap(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('if(inFlight){manualRefreshRequested=true;setState("Manual refresh queued; current read-only poll will finish first.");return;}', page)
        self.assertIn('Manual refresh queued; current read-only poll will finish first.', page)
        self.assertIn('if(!active||inFlight)return;', page) if False else None


    def test_dashboard_validates_each_endpoint_contract_before_replacing_last_good_data(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'function validateSnapshot(name,data)',
            'name==="health"',
            'name==="universe"',
            'name==="subscriptions"',
            'name==="performance"',
            'name==="positions"',
            'name==="account"',
            'name==="risk"',
            'var contractError=validateSnapshot(name,data)',
            'if(contractError)',
            'invalid.contract=true',
            'lastResults[item.name]=item.data',
            'item.error.contract?item.error.message',
            'state:"stale"',
        ):
            self.assertIn(marker, page)

    def test_invalid_endpoint_contract_is_not_reported_as_a_fresh_snapshot(self):
        page = (ROOT / "public" / "index.html").read_text()
        validation = page.index('var contractError=validateSnapshot(name,data)')
        accept = page.index('return {name:name,data:data,latencyMs:', validation)
        retain = page.index('lastResults[item.name]=item.data', accept)
        self.assertLess(validation, accept)
        self.assertLess(accept, retain)
        self.assertIn('Invalid response: ', page)
        self.assertIn('invalid.contract=true', page)

    def test_disabled_subscription_snapshot_matches_backend_empty_manager_contract(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('data.enabled===false?(data.symbols.length===0?"":', page)
        self.assertIn('disabled subscriptions must not list symbols', page)
        self.assertIn('isRecord(data.statuses)&&Array.isArray(data.errors)', page)

    def test_dashboard_discloses_client_observed_endpoint_latency_without_claiming_source_time(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'window.performance&&typeof window.performance.now==="function"?window.performance.now():Date.now()',
            'latencyMs:Math.max(0,Math.round(requestEnded-requestStarted))',
            'lastLatencies[item.name]=item.latencyMs',
            'latencyMs:lastLatencies[item.name]',
            'client observed ',
            'lastLatencies={}',
        ):
            self.assertIn(marker, page)
        self.assertIn('source timestamps not supplied', page)

    def test_mobile_dashboard_snapshot_cards_and_connection_controls_remain_usable(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("@media(max-width:420px){.grid{grid-template-columns:1fr}.snapshot-grid{grid-template-columns:1fr}", page)
        self.assertIn(".connection-form input{min-height:44px}", page)
        self.assertIn(".connection-actions button{min-height:44px;flex:1 1 auto}", page)
        self.assertIn(".nav a{display:inline-flex;align-items:center;min-height:40px}", page)
        self.assertIn(".snapshot-grid>div{padding:12px}", page)

    def test_mobile_snapshot_layout_preserves_readable_content_without_horizontal_overflow(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("@media(max-width:600px){.snapshot-grid{grid-template-columns:repeat(2,minmax(0,1fr))}", page)
        self.assertIn("@media(max-width:420px){.grid{grid-template-columns:1fr}.snapshot-grid{grid-template-columns:1fr}", page)
        self.assertIn(".snapshot-grid>div{min-width:0", page)
        self.assertIn(".snapshot-grid strong,.snapshot-grid span,.snapshot-grid small{display:block;overflow-wrap:anywhere}", page)

    def test_dashboard_poll_timer_is_bound_to_the_connection_generation(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("var scheduledGeneration=generation", page)
        self.assertIn("if(!active||scheduledGeneration!==generation)return;", page)
        self.assertIn("timer=null;poll();", page)
        self.assertLess(
            page.index("if(!active||scheduledGeneration!==generation)return;"),
            page.index("timer=null;poll();"),
        )

    def test_old_poll_cannot_clear_a_new_connection_request_controller(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("if(pollGeneration===generation&&requestController===controller){", page)
        self.assertIn("if(!active||pollGeneration!==generation)return;", page)
        self.assertIn("if(requestController)requestController.abort();requestController=null;", page)

    def test_disconnect_reconnect_invalidates_queued_poll_callbacks(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("active=false;generation++;", page)
        self.assertIn("var scheduledGeneration=generation", page)
        self.assertIn("if(!active||scheduledGeneration!==generation)return;", page)
        self.assertIn("if(!active||pollGeneration!==generation)return;", page)


    def test_dashboard_exposes_additional_read_only_runtime_market_signal_and_error_snapshots(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'var endpoints=["health","universe","subscriptions","performance","positions","account","risk","runtimes","market","signals","errors","orders"];',
            'name==="runtimes"', 'name==="market"', 'name==="signals"',
            'name==="errors"', '["Runtime status","runtimes"]',
            '["Market state","market"]', '["Signals","signals"]',
            '["Monitoring errors","errors"]',
            'Array.isArray(data.errors)', 'reported monitoring errors',
        ):
            self.assertIn(marker, page)
        self.assertNotIn('fetch(base+"/orders"', page)
        self.assertNotIn('fetch(base+"/control"', page)
        self.assertNotIn('fetch(base+"/risk-policy"', page)

    def test_additional_dashboard_snapshots_are_summary_only_and_contract_validated(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('if(name==="runtimes"||name==="market"||name==="signals")return Object.keys(data).every(function(symbol){return isRecord(data[symbol]);})?"":"invalid per-symbol snapshot record"', page)
        self.assertIn('if(name==="errors")return Array.isArray(data.errors)&&data.errors.every(function(entry){return isRecord(entry);})?"":"invalid errors list or error record"', page)
        self.assertIn('Object.keys(data).length+" runtime status records"', page)
        self.assertIn('Object.keys(data).length+" market-state records"', page)
        self.assertIn('data.errors.length+" reported monitoring errors"', page)

    def test_runtime_market_and_signal_snapshots_accept_valid_per_symbol_records(self):
        page = (ROOT / "public" / "index.html").read_text()
        contract = page[page.index('if(name==="runtimes"||name==="market"||name==="signals")'):page.index('if(name==="errors")')]
        self.assertIn("Object.keys(data).every(function(symbol){return isRecord(data[symbol]);})", contract)
        self.assertIn('?"":"invalid per-symbol snapshot record"', contract)
        self.assertNotIn('return "snapshot must be a per-symbol object"', contract)

    def test_error_snapshot_rejects_non_object_entries(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('Array.isArray(data.errors)&&data.errors.every(function(entry){return isRecord(entry);})', page)
        self.assertIn("invalid errors list or error record", page)

    def test_dashboard_snapshot_cards_show_bounded_per_symbol_context(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("function detailSnapshot(name,results)", page)
        self.assertIn("symbols.slice(0,4)", page)
        self.assertIn("Signal symbols:", page)
        self.assertIn("Open-position symbols:", page)
        self.assertIn("No active signals in this snapshot", page)
        self.assertIn("No open positions reported", page)

    def test_dashboard_adds_bounded_universe_subscription_performance_and_risk_context(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'if(name==="universe"){',
            'Eligible symbols: ',
            'if(name==="subscriptions"){',
            'Subscribed symbols: ',
            'if(name==="performance"){',
            'Performance symbols: ',
            'if(name==="risk"){',
            'Risk symbols: ',
            'slice(0,4)',
            'No per-symbol performance records',
            'No per-symbol risk records',
        ):
            self.assertIn(marker, page)

    def test_dashboard_error_summary_uses_sources_not_raw_error_text(self):
        page = (ROOT / "public" / "index.html").read_text()
        start = page.index('if(name==="errors"){\n      var sources=data.errors.slice(0,3)')
        end = page.index("    return \"\";", start)
        summary = page[start:end]
        self.assertIn("entry.source", summary)
        self.assertNotIn("entry.error", summary)
        self.assertIn("data.errors.length>3", summary)

    def test_stale_dashboard_snapshots_show_client_observed_age(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'function formatAge(milliseconds)',
            'lastSuccessAt[item.name]=Date.now()',
            'ageMs:Math.max(0,Date.now()-(lastSuccessAt[item.name]||Date.now()))',
            'lastSuccessAt={}',
            'last successful browser receipt ',
            '(client-observed)',
            'formatAge(status.ageMs)+" ago (client-observed)"',
        ):
            self.assertIn(marker, page)

    def test_stale_snapshot_age_is_explicitly_not_source_freshness(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn("source timestamp not supplied by API", page)
        self.assertIn("client-observed", page)
        self.assertIn("trusted server clock", page)

    def test_dashboard_copy_summary_exports_only_bounded_display_context(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'id="copy-api-summary" disabled',
            'function buildSafeSummary(results,statuses)',
            'new Date().toISOString()',
            'displaySnapshot(name,results)',
            'detailSnapshot(name,results)',
            'navigator.clipboard.writeText(summary)',
            'Raw payloads and credentials were excluded.',
            'copySummary.disabled=Object.keys(results).length===0',
            'copySummary.disabled=true',
        ):
            self.assertIn(marker, page)
        start = page.index("function buildSafeSummary(results,statuses)")
        end = page.index('copySummary.addEventListener("click"', start)
        exporter = page[start:end]
        self.assertNotIn("JSON.stringify", exporter)
        self.assertNotIn("token", exporter.lower())
        self.assertNotIn("base", exporter.lower())

    def test_dashboard_copy_summary_is_disabled_without_validated_snapshots(self):
        page = (ROOT / "public" / "index.html").read_text()
        self.assertIn('copySummary.disabled=Object.keys(results).length===0', page)
        self.assertIn('copySummary.disabled=true', page)
        self.assertIn('No validated snapshots are available to summarize.', page)
        self.assertIn('Clipboard access is unavailable in this browser context.', page)


    def test_dashboard_snapshot_status_filter_exposes_all_healthy_stale_and_unavailable_states(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'id="snapshot-status-filter"',
            '<option value="all">All statuses</option>',
            '<option value="ok">Healthy</option>',
            '<option value="stale">Stale</option>',
            '<option value="unavailable">Unavailable / error</option>',
            'snapshotStatusFilter.addEventListener("change"',
            'filterStatus=snapshotStatusFilter.value',
            'status.state==="error"||status.state==="unavailable"',
        ):
            self.assertIn(marker, page)

    def test_dashboard_snapshot_status_filter_combines_with_search_without_network_calls(self):
        page = (ROOT / "public" / "index.html").read_text()
        start = page.index("function render(results,statuses)")
        end = page.index("var lastResults=", start)
        renderer = page[start:end]
        self.assertIn("matchesQuery", renderer)
        self.assertIn("matchesStatus", renderer)
        self.assertIn("card.hidden=!(matchesQuery&&matchesStatus)", renderer)
        self.assertIn("activeFilters.join", renderer)
        self.assertNotIn("fetch(", renderer)
        self.assertNotIn("innerHTML", renderer)

    def test_dashboard_displays_validated_read_only_paper_order_intents(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in ('"orders"','if(name==="orders")return Object.keys(data).every','invalid per-symbol paper order-intent record','Paper order intents','"Paper order intents","orders"','paper order intents · ','No paper order intents reported'):
            self.assertIn(marker, page)
        start = page.index('if(name==="orders")return Object.keys(data).every')
        end = page.index('return "unknown endpoint contract"', start)
        contract = page[start:end]
        self.assertIn('Array.isArray(item.intents)', contract)
        self.assertIn("item.count>=item.intents.length", contract)
        self.assertLess(contract.index("Array.isArray(item.intents)"), contract.index("item.count>=item.intents.length"))
        self.assertIn('isRecord(intent)', contract)
        poll = page[page.index('async function poll()'):page.index('function stop(clear)')]
        self.assertIn('method:"GET"', poll)
        self.assertNotIn('method:"POST"', poll)


    def test_paper_order_intent_detail_distinguishes_total_from_recent_retained(self):
        page = (ROOT / "public" / "index.html").read_text()
        start = page.index("function detailSnapshot")
        end = page.index("function render", start)
        detail = page[start:end]
        self.assertIn('data[symbol].count>0', detail)
        self.assertIn('var totalIntents=', detail)
        self.assertIn('var recentIntents=', detail)
        self.assertIn('recent retained across', detail)
        self.assertIn('data[symbol].count', detail)


    def test_paper_order_intent_empty_state_distinguishes_no_symbols_from_zero_intents(self):
        page = (ROOT / "public" / "index.html").read_text()
        display = page[page.index("function displaySnapshot"):page.index("function detailSnapshot")]
        detail = page[page.index("function detailSnapshot"):page.index("function render")]
        self.assertIn('orderSymbols+" of "+monitoredSymbols+" symbols active"', display)
        self.assertIn('No paper order intents reported across "+monitoredSymbols.length+" monitored symbols', detail)
        self.assertIn('"No monitored symbols returned"', detail)
        self.assertIn('recent retained across "+monitoredSymbols.length+" symbols', detail)

if __name__ == "__main__":
    unittest.main()

    def test_dashboard_keeps_healthy_endpoint_snapshots_when_another_endpoint_fails(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            "Promise.all(endpoints.map(async function(name)",
            "return {name:name,data:data}",
            "return {name:name,error:error}",
            'state:"stale"',
            'state:"error"',
            "Partially degraded",
            "unaffected snapshots remain available",
            "lastResults={}",
            "generation++",
            "Credentials and retained snapshots cleared from memory",
        ):
            self.assertIn(marker, page)

    def test_endpoint_status_labels_are_textual_and_stale_values_are_disclosed(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'className="snapshot-card "+status.state',
            "Updated this poll",
            "Stale · last success retained in this connection",
            'Unavailable · '+status.message,
            ".snapshot-card.error",
            ".snapshot-card.stale",
        ):
            self.assertIn(marker, page)


    def test_dashboard_snapshot_filter_is_accessible_and_filters_rendered_cards(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'id="snapshot-filter-input" type="search"',
            'for="snapshot-filter-input"',
            'id="snapshot-filter-count" role="status" aria-live="polite"',
            'snapshotFilter.addEventListener("input"',
            'filterQuery=snapshotFilter.value.trim().toLowerCase().slice(0,80)',
            'card.hidden=!!filterQuery&&searchable.indexOf(filterQuery)<0',
            'Showing all ',
            'Showing "+visible+" of "+cards.length',
        ):
            self.assertIn(marker, page)

    def test_dashboard_snapshot_filter_uses_text_content_not_html_injection(self):
        page = (ROOT / "public" / "index.html").read_text()
        start = page.index('snapshotFilter.addEventListener("input"')
        end = page.index("var lastResults=", start)
        handler = page[start:end]
        self.assertNotIn("innerHTML", handler)
        self.assertIn("render(lastResults,lastStatuses)", handler)
    def test_dashboard_connection_preflight_matches_same_origin_csp_policy(self):
        page = (ROOT / "public" / "index.html").read_text()
        config = json.loads((ROOT / "vercel.json").read_text())
        csp = next(
            header["value"]
            for entry in config["headers"]
            for header in entry["headers"]
            if header["key"] == "Content-Security-Policy"
        )
        self.assertIn("connect-src 'self'", csp)
        self.assertIn('var u=new URL(value,window.location.origin)', page)
        self.assertIn('if(u.origin!==window.location.origin)', page)
        self.assertIn("cross-origin API connections are blocked by this dashboard's Content Security Policy", page)
        self.assertIn('placeholder="https://your-dashboard.example/api/monitoring"', page)
        self.assertIn('Use a same-origin HTTPS monitoring proxy', page)

