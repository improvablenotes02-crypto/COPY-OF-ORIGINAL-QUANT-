"""
====================================================

QuantEngine - Secure Remote / Mobile Control Foundation

dashboard.py -- mobile-responsive PWA dashboard (Phase 9P-k-D).

A self-contained, stdlib-only, dependency-free PWA that the remote
gateway serves. It is the MOBILE CLIENT: a phone browser is enough
to monitor (VIEW) and control (CONTROL / EMERGENCY) the PAPER
runtime through the role-gated gateway.

Design rules the dashboard obeys:

  * VIEW / CONTROL / EMERGENCY roles are the only remote tiers. It
    never places orders, never requests a strategy/risk/parameter
    change, never requests LIVE-mode: those
    routes do not exist on the remote surface at all, and the UI
    renders no control affordance the principal's role lacks.
  * It renders SERVER RESPONSES VERBATIM. It does NOT compute its
    own P&L / risk / exposure / position numbers -- the authoritative
    Control API is the only arithmetic source.
  * It shows PAPER / LIVE unmistakably and reflects the lifecycle
    state from /health.
  * It models connection state CONNECTED / DEGRADED / DISCONNECTED
    and a data-freshness age so stale data is unmistakable.
  * It never stores exchange credentials; the only credential is the
    per-role gateway token, kept in JavaScript memory only and sent
    only in the Authorization header. Reloading the page requires a
    fresh token entry.

This module only stores the static asset STRINGS; it performs no
I/O. The gateway binds these to routes (/, /index.html, /app.js,
/app.css, /manifest.json, /sw.js) so no separate static server or
build step is needed.

Stdlib only.
====================================================
"""

CSS = r"""
:root {
  --bg: #0e1117; --panel: #161b22; --line: #2a3038;
  --txt: #e6edf3; --mut: #8b949e; --ok: #3fb950;
  --warn: #d29922; --bad: #f85149; --accent: #58a6ff;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: var(--bg);
  color: var(--txt); font-family: system-ui, -apple-system, sans-serif; }
body { padding: 12px; max-width: 720px; margin: 0 auto;
  padding-bottom: 84px; }
h1 { font-size: 20px; margin: 8px 0 4px; }
.sub { color: var(--mut); font-size: 13px; margin-bottom: 12px; }
.card { background: var(--panel); border: 1px solid var(--line);
  border-radius: 12px; padding: 14px; margin-bottom: 12px; }
.row { display: flex; justify-content: space-between; align-items: center;
  padding: 6px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
.row:last-child { border-bottom: none; }
.row .k { color: var(--mut); }
.row .v { font-weight: 600; text-align: right; word-break: break-word; }
.badge { display: inline-block; padding: 2px 10px; border-radius: 999px;
  font-size: 13px; font-weight: 700; }
.badge.paper { background: rgba(63,185,80,.15); color: var(--ok); }
.badge.live { background: rgba(248,81,73,.2); color: var(--bad); }
.badge.state { background: rgba(88,166,255,.15); color: var(--accent); }
.badge.conn { background: rgba(139,148,158,.15); color: var(--mut); }
.badge.conn.ok { color: var(--ok); }
.badge.conn.deg { color: var(--warn); }
.badge.conn.bad { color: var(--bad); }
.bar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
  margin-bottom: 12px; }
button, .btn { background: var(--panel); color: var(--txt);
  border: 1px solid var(--line); border-radius: 8px; padding: 8px 14px;
  font-size: 14px; cursor: pointer; }
button.primary { background: var(--accent); color: #0b0f14;
  border-color: var(--accent); font-weight: 700; }
button.danger { background: var(--bad); color: #fff; border-color: var(--bad); }
button:disabled { opacity: .4; cursor: not-allowed; }
#token { width: 100%; padding: 10px; border-radius: 8px;
  border: 1px solid var(--line); background: var(--panel);
  color: var(--txt); font-size: 14px; }
.mono { font-family: ui-monospace, monospace; }
.mut { color: var(--mut); font-size: 13px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit,minmax(150px,1fr));
  gap: 10px; }
.tile { background: var(--panel); border: 1px solid var(--line);
  border-radius: 10px; padding: 12px; }
.tile .t { color: var(--mut); font-size: 12px; }
.tile .n { font-size: 18px; font-weight: 700; margin-top: 2px; word-break: break-word;}
.controls { display: flex; gap: 8px; flex-wrap: wrap; }
.spin { color: var(--mut); font-size: 13px; text-align: center;
  padding: 20px 0; }
.foot { position: fixed; left: 0; right: 0; bottom: 0; z-index: 5;
  background: rgba(14,17,23,.96); border-top: 1px solid var(--line);
  padding: 8px 12px; text-align: center; color: var(--mut); font-size: 12px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { text-align: left; padding: 6px 4px; border-bottom: 1px solid var(--line); }
th { color: var(--mut); font-weight: 600; }
.notice { padding: 10px; border-radius: 8px; margin: 8px 0; font-size: 13px; }
.notice.warn { background: rgba(210,153,34,.12); color: var(--warn); }
.notice.bad { background: rgba(248,81,73,.12); color: var(--bad); }
"""

JS = r"""
(function () {
  "use strict";

  var API = {
    request: function (path, token, options) {
      var controller = new AbortController();
      var timeout = setTimeout(function () { controller.abort(); }, 12000);
      options = options || {};
      options.headers = options.headers || {};
      options.headers.Authorization = "Bearer " + token;
      options.signal = controller.signal;
      return fetch(path, options).then(function (r) {
        return r.text().then(function (raw) {
          var body = null;
          try { body = raw ? JSON.parse(raw) : {}; } catch (_) {
            body = { detail: "Gateway returned a non-JSON response" };
          }
          return { status: r.status, body: body };
        });
      }).finally(function () { clearTimeout(timeout); });
    },
    get: function (path, token) {
      return this.request(path, token, { method: "GET" });
    },
    post: function (path, body, token) {
      return this.request(path, token, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
    }
  };

  var state = {
    token: "",
    role: null,
    conn: "disconnected",   // connected | degraded | disconnected
    lastOk: null,
    health: null,
    extended: { readiness: null, risk: null, performance: null, journal: null, strategy: null },
    telemetry: { market: null, subscriptions: null, signals: null, orders: null, errors: null },
    telemetryMeta: {},
    pollTimer: null,
    telemetryTimer: null,
    extendedTimer: null,
    extendedKickTimer: null,
    telemetryInFlightToken: "",
    extendedInFlightToken: ""
  };

  var $ = function (id) { return document.getElementById(id); };

  function setToken(t) {
    state.token = t || "";
  }

  function connLabel() {
    if (state.conn === "connected") return { c: "CONNECTED", k: "ok" };
    if (state.conn === "degraded") return { c: "DEGRADED", k: "deg" };
    return { c: "DISCONNECTED", k: "bad" };
  }

  function renderHeader() {
    var badge = $("modeBadge");
    // PAPER/LIVE is surfaced by the server (/health runtime_mode); the
    // remote surface can NEVER enable LIVE, so this reflects the
    // engine's own authoritative configured mode, unmistakably.
    var mode = state.health && state.health.runtime_mode === "LIVE" ? "LIVE" : "PAPER";
    badge.textContent = mode;
    badge.className = "badge " + (mode === "LIVE" ? "live" : "paper");

    var conn = connLabel();
    var c = $("connBadge");
    c.textContent = conn.c;
    c.className = "badge conn " + conn.k;

    $("lifecycleRow").textContent = (state.health && state.health.lifecycle_state) ||
      "Unavailable";

    var age = "Unavailable";
    if (state.lastOk) {
      var s = Math.floor((Date.now() - state.lastOk) / 1000);
      age = s < 60 ? s + "s ago" : Math.floor(s / 60) + "m ago";
    }
    $("freshRow").textContent = age;

    var role = $("roleBadge");
    role.textContent = state.role ? "ROLE:" + state.role : "no role";
    role.className = "badge state " + (state.role ? "" : "conn");
  }

  function showButtons() {
    var canControl = state.role === "CONTROL" || state.role === "EMERGENCY";
    var canEmergency = state.role === "EMERGENCY";
    $("btnStart").disabled = !canControl;
    $("btnStop").disabled = !canControl;
    $("btnRestart").disabled = !canControl;
    $("btnEmergency").disabled = !canEmergency;
  }

  function render(app) {
    renderHeader();
    showButtons();
    if (!app.health) { $("healthCard").innerHTML = "<div class='spin'>No data yet</div>"; }
    else {
      var feed = app.health.data_feed || {};
      var feedStatus = feed.fresh === true ? "FRESH" : (feed.fresh === false ? "DEGRADED / UNAVAILABLE" : "NOT REPORTED");
      var healthHtml = tiles([
        ["Lifecycle", app.health.lifecycle_state || "Unavailable"],
        ["Engine", app.health.engine_started ? "Running" : "Stopped"],
        ["Runtimes", String(app.health.runtimes ?? "Unavailable")],
        ["Uptime (s)", fmtNum(app.health.uptime_seconds)],
        ["Polls", String(app.health.polls ?? "Unavailable")],
        ["Data feed", feedStatus],
        ["Tracked feeds", fmtNum(feed.tracked)],
        ["Receiving feeds", String(Array.isArray(feed.live) ? feed.live.length : 0)],
        ["Waiting for delivery", String(feed.transitional && typeof feed.transitional === "object" ? Object.keys(feed.transitional).length : 0)],
        ["Feed reason", feed.reason || "Unavailable"]
      ]);
      var degraded = feed.degraded && typeof feed.degraded === "object" ? Object.keys(feed.degraded).sort() : [];
      if (degraded.length) {
        healthHtml += "<div class='notice warn'>Degraded feeds</div>";
        degraded.slice(0, 20).forEach(function (symbol) { healthHtml += "<div class='row'><span class='k'>" + esc(symbol) + "</span><span class='v mono'>" + esc(feed.degraded[symbol]) + "</span></div>"; });
        if (degraded.length > 20) healthHtml += "<div class='notice warn'>Degraded feed list limited to 20 symbols</div>";
      }
      var transitional = feed.transitional && typeof feed.transitional === "object" ? Object.keys(feed.transitional).sort() : [];
      if (transitional.length) {
        healthHtml += "<div class='notice warn'>Awaiting actual feed delivery</div>";
        transitional.slice(0, 20).forEach(function (symbol) { healthHtml += "<div class='row'><span class='k'>" + esc(symbol) + "</span><span class='v mono'>" + esc(feed.transitional[symbol]) + "</span></div>"; });
        if (transitional.length > 20) healthHtml += "<div class='notice warn'>Transitional feed list limited to 20 symbols</div>";
      }
      $("healthCard").innerHTML = healthHtml;
    }
    $("universeCard").innerHTML = app.universe
      ? tiles([["Eligible", String(app.universe.eligible_count ?? "Unavailable")],
               ["Mode", app.universe.mode || "Unavailable"]])
      : "<div class='spin'>Unavailable</div>";
    renderAccount(app);
    renderPositions(app);
    var telemetry = state.telemetry || {};
    renderMarket(app.market || telemetry.market);
    renderSubscriptions(app.subscriptions || telemetry.subscriptions);
    renderSignals(app.signals || telemetry.signals);
    renderOrders(telemetry.orders);
    renderErrors(telemetry.errors);
    renderExtended(app.extended || state.extended);
  }

  function renderMarket(market) {
    var node = $("marketCard");
    if (!market || !Object.keys(market).length) { node.innerHTML = "<div class='mut'>No market-state snapshots available</div>"; return; }
    var meta = market.__meta__ || {};
    var symbols = Object.keys(market).filter(function (key) { return key !== "__meta__"; }).sort();
    var health = meta.health_counts || {}, freshness = meta.freshness_counts || {};
    var html = tiles([["Displayed symbols", String(meta.displayed_symbol_count != null ? meta.displayed_symbol_count : symbols.length)], ["Total runtimes", String(meta.total_runtime_count != null ? meta.total_runtime_count : symbols.length)], ["Ready", String(health.READY || 0)], ["Disconnected", String(health.DISCONNECTED || 0)], ["Stale", String(health.STALE || 0)], ["Unknown / future", String((health.UNKNOWN || 0) + (health.FUTURE_TIMESTAMP || 0))], ["Fresh timestamps", String(freshness.FRESH || 0)], ["Missing market", String((meta.missing_pipeline_count || 0) + (meta.missing_market_count || 0))]]);
    symbols.slice(0, 50).forEach(function (symbol) {
      var item = market[symbol] || {};
      var healthStatus = item.market_data_health_status || "UNKNOWN";
      var healthClass = healthStatus === "READY" ? "ok" : (healthStatus === "UNKNOWN" || healthStatus === "FUTURE_TIMESTAMP" ? "warn" : "deg");
      html += "<div class='card' style='margin:8px 0'><div class='row'><strong>" + esc(symbol) + "</strong><span class='badge " + healthClass + "'>" + esc(healthStatus) + "</span><span class='mut'>" + esc(item.market_data_freshness_status || "UNKNOWN") + " freshness</span></div>";
      html += tiles([["Subscription lifecycle", item.subscription_status || "UNKNOWN"], ["Feed delivering", item.connected === true ? "YES" : "NO"], ["Mark", fmtNum(item.mark_price)], ["Bid", fmtNum(item.best_bid)], ["Ask", fmtNum(item.best_ask)], ["Spread", fmtNum(item.spread)], ["Timeframe", item.timeframe || "Unavailable"], ["Candle timestamp", item.timestamp || "Unavailable"], ["Candle age (s)", fmtNum(item.candle_timestamp_age_seconds)], ["Timestamp status", item.candle_timestamp_age_status || "UNKNOWN"], ["Runtime receive age (s)", fmtNum(item.candle_receive_age_seconds)], ["Receive status", item.candle_receive_age_status || "UNKNOWN"], ["Bucket start → receive (s)", fmtNum(item.candle_to_runtime_receive_seconds)], ["Bucket/receive status", item.candle_to_runtime_receive_status || "UNKNOWN"], ["Timestamp basis", item.candle_timestamp_basis || "Unavailable"], ["Receive basis", item.candle_receive_basis || "Unavailable"], ["Contract spec", item.contract_spec_status || "Unavailable"]]);
      if (item.contract_spec_reason) html += "<div class='mut'>Contract evidence: " + esc(item.contract_spec_reason) + "</div>";
      html += "<div class='mut mono'>" + esc(item.exchange || "") + (item.instrument_id ? " · " + esc(item.instrument_id) : "") + "</div></div>";
    });
    if (meta.runtime_truncated || symbols.length > 50) html += "<div class='notice warn'>Market-state details are capped; counts above describe the full runtime population.</div>";
    if (meta.duplicate_symbol_count) html += "<div class='notice warn'>" + esc(meta.duplicate_symbol_count) + " duplicate runtime symbols omitted from the symbol view.</div>";
    node.innerHTML = html;
  }

  function renderSubscriptions(subscriptions) {
    var node = $("subscriptionsCard");
    if (!subscriptions || subscriptions.enabled !== true) { node.innerHTML = "<div class='mut'>Subscription diagnostics unavailable</div>"; return; }
    var meta = subscriptions.__meta__ || {}, counts = meta.status_counts || {};
    var statuses = subscriptions.statuses || {}, keys = Object.keys(statuses).sort();
    var html = tiles([["Tracked", String(meta.total_symbol_count != null ? meta.total_symbol_count : keys.length)], ["Connected", String(counts.CONNECTED || 0)], ["Disconnected", String(counts.DISCONNECTED || 0)], ["Stale", String(counts.STALE || 0)], ["Errors", String(counts.ERROR || 0)], ["Unknown", String(counts.UNKNOWN || 0)], ["Error records", String(meta.total_error_count != null ? meta.total_error_count : (Array.isArray(subscriptions.errors) ? subscriptions.errors.length : 0))]]);
    if (!keys.length) html += "<div class='mut'>No subscribed instruments</div>";
    keys.slice(0, 50).forEach(function (symbol) {
      var item = statuses[symbol];
      var label = typeof item === "string" ? item : (item && (item.status || item.state || item.lifecycle) || "UNKNOWN");
      html += "<div class='row'><span class='k'>" + esc(symbol) + "</span><span class='v mono'>" + esc(label) + "</span></div>";
    });
    if (meta.symbols_truncated || keys.length > 50) html += "<div class='notice warn'>Subscription detail capped; status totals cover all tracked symbols.</div>";
    if (meta.errors_truncated) html += "<div class='notice warn'>Error detail capped at the API boundary.</div>";
    node.innerHTML = html;
  }

  function renderSignals(signals) {
    var node = $("signalsCard");
    if (!signals || typeof signals !== "object") { node.innerHTML = "<div class='mut'>Signal snapshot unavailable</div>"; return; }
    var meta = signals.__meta__ || {}, keys = Object.keys(signals).filter(function (key) { return key !== "__meta__"; }).sort();
    if (!keys.length) { node.innerHTML = "<div class='mut'>No runtime signal snapshots</div>"; return; }
    var rows = [], symbolCount = keys.length, eligibility = meta.eligibility_counts || {}, eligible = eligibility.ELIGIBLE || 0, blocked = eligibility.BLOCKED || 0, eligibilityUnknown = eligibility.UNKNOWN || 0;
    keys.slice(0, 50).forEach(function (symbol) {
      var record = signals[symbol] || {};
      var candidates = Array.isArray(record.signals) ? record.signals : [];
      if (!candidates.length && record.signal && typeof record.signal === "object") candidates = [record.signal];
      if (!candidates.length) {
        rows.push({symbol: symbol, signal: null});
        return;
      }
      candidates.forEach(function (signal) {
        if (!signal || typeof signal !== "object" || rows.length >= 100) return;
        rows.push({symbol: symbol, signal: signal});
      });
    });
    var html = tiles([["Displayed symbols", String(meta.displayed_runtime_count != null ? meta.displayed_runtime_count : symbolCount)], ["Total runtimes", String(meta.total_runtime_count != null ? meta.total_runtime_count : symbolCount)], ["Candidates", String(meta.total_candidate_count != null ? meta.total_candidate_count : (eligible + blocked + eligibilityUnknown))], ["Eligible", String(eligible)], ["Blocked", String(blocked)], ["Eligibility unknown", String(eligibilityUnknown)]]);
    if (meta.runtime_truncated || meta.candidate_truncated) html += "<div class='notice warn'>Signal details capped; eligibility counts cover the full runtime population.</div>";
    rows.forEach(function (item) {
      var signal = item.signal;
      if (!signal) {
        html += "<div class='row'><span class='k'>" + esc(item.symbol) + "</span><span class='v mono'>No current setup signal</span></div>";
        return;
      }
      var direction = signal.direction || signal.signal_type || "UNSPECIFIED";
      var eligibility = signal.trade_eligible === true ? "ELIGIBLE" : (signal.trade_eligible === false ? "BLOCKED" : "NOT REPORTED");
      var values = [["Direction", direction], ["Lifecycle", signal.lifecycle], ["Trade eligibility", eligibility], ["Blocking reason", signal.entry_rejection_reason], ["Structural validity", signal.structurally_valid], ["Entry", signal.entry], ["Stop", signal.stop_loss], ["Target", signal.take_profit], ["Risk/reward", signal.risk_reward], ["Confidence", signal.confidence], ["Score", signal.score], ["Zone age (bars)", signal.zone_age_bars], ["Zone freshness", signal.zone_freshness], ["Zone distance (ATR)", signal.zone_distance_atr], ["Setup ID", signal.setup_id], ["Canonical ID", signal.canonical_id]];
      values = values.filter(function (row) { return row[1] !== undefined && row[1] !== null && row[1] !== ""; })
        .map(function (row) { return [row[0], typeof row[1] === "number" ? fmtNum(row[1]) : String(row[1])]; });
      html += "<div class='card' style='margin:8px 0'><div class='row'><strong>" + esc(item.symbol) + "</strong><span class='badge " + (signal.trade_eligible === true ? "ok" : (signal.trade_eligible === false ? "deg" : "")) + "'>" + esc(eligibility) + "</span></div>" + tiles(values) + "<div class='mut'>Signal snapshot only — not an order or execution instruction</div></div>";
    });
    if (keys.length > 50) html += "<div class='notice warn'>Signal symbols limited to first 50</div>";
    if (rows.length >= 100) html += "<div class='notice warn'>Candidate display capped at 100; runtime data is unchanged</div>";
    node.innerHTML = html;
  }
  function telemetryFreshnessHtml() {
    var labels = [["health", "Health", 20], ["universe", "Universe", 20], ["account", "Account", 20], ["positions", "Positions", 20], ["market", "Market", 45], ["subscriptions", "Subscriptions", 45], ["signals", "Signals", 45], ["orders", "Orders", 45], ["errors", "Errors", 45], ["extended", "Extended analytics", 120]];
    var meta = state.telemetryMeta || {}, now = Date.now(), html = "<div class='mut'>Request health · age since browser receipt, not source-event time</div>";
    labels.forEach(function (item) {
      var r = meta[item[0]] || {}, age = r.lastSuccessAt ? Math.max(0, Math.floor((now-r.lastSuccessAt)/1000)) : null;
      var status = age === null ? "UNAVAILABLE" : (r.lastStatus === 200 && age <= item[2] ? "CURRENT" : "STALE");
      var detail = age === null ? "No successful response" : "Last success " + age + "s ago";
      if (r.lastStatus && r.lastStatus !== 200) detail += " · latest request " + String(r.lastStatus);
      if (typeof r.lastDurationMs === "number") detail += " · " + r.lastDurationMs + "ms";
      html += "<div class='row'><span class='k'>"+esc(item[1])+"</span><span class='v mono'>"+esc(status+" · "+detail)+"</span></div>";
    });
    return html;
  }
  function renderErrors(payload) {
    var node = $("errorsCard"), html = telemetryFreshnessHtml();
    if (!payload || typeof payload !== "object") { node.innerHTML = html + "<div class='mut'>Operational error details unavailable</div>"; return; }
    var meta = payload.__meta__ || {}, errors = Array.isArray(payload.errors) ? payload.errors : [], sources = meta.source_counts || {};
    html += tiles([["Total errors", String(meta.total_error_count != null ? meta.total_error_count : errors.length)], ["Scheduler", String(sources.refresh_scheduler || 0)], ["Subscriptions", String(sources.subscriptions || 0)], ["Displayed", String(meta.displayed_error_count != null ? meta.displayed_error_count : errors.length)]]);
    if (!errors.length) html += "<div class='mut'>No operational errors reported</div>";
    errors.slice(0, 30).forEach(function (entry) {
      html += "<div class='row'><span class='k'>" + esc(entry.source || "unknown") + (entry.symbol ? " · " + esc(entry.symbol) : "") + "</span><span class='v mono'>" + esc(entry.error || "Unavailable") + "</span></div>";
    });
    if (meta.errors_truncated || errors.length > 30) html += "<div class='notice warn'>Error details are capped; totals above cover all reported errors.</div>";
    node.innerHTML = html;
  }

  function renderExtended(data) {
    data = data || {};
    function metrics(nodeId, title, payload, nested, keys) {
      var node = $(nodeId);
      if (!payload || payload.status === "UNAVAILABLE" || payload.available === false) {
        node.innerHTML = "<div class=\"mut\">" + esc(title) + " — unavailable</div>";
        return;
      }
      var source = nested && payload[nested] && typeof payload[nested] === "object" ? payload[nested] : payload;
      var values = [];
      keys.forEach(function (key) {
        var value = source[key];
        if (value === null || value === undefined || typeof value === "object") return;
        values.push([key.replace(/_/g, " "), typeof value === "number" ? fmtNum(value) : String(value)]);
      });
      var html = "<div class=\"mut\" style=\"margin-bottom:8px\">" + esc(title) + "</div>";
      html += values.length ? tiles(values) : "<div class=\"mut\">No reported metrics</div>";
      if (payload.provenance) html += "<div class=\"mut\" style=\"margin-top:8px\">Provenance: " + esc(payload.provenance) + "</div>";
      if (payload.execution_authorized === false) html += "<div class=\"mut\">Execution authorization: disabled</div>";
      node.innerHTML = html;
    }
    metrics("readinessCard", "Paper readiness", data.readiness, null, ["status", "ready", "reason", "profile_name"]);
    if (data.readiness && data.readiness.costs) {
      var costs = data.readiness.costs;
      var costRows = [
        ["Per-trade cost (configured units)", costs.per_trade],
        ["Cost rate", costs.rate],
        ["Slippage (bps)", costs.slippage_bps],
        ["Cost evidence known", costs.known === true ? "yes" : "no"],
        ["Venue source present", costs.venue_source_present === true ? "yes" : "no"]
      ].map(function (row) {
        return [row[0], typeof row[1] === "number" ? fmtNum(row[1]) : String(row[1] === undefined || row[1] === null ? "Unavailable" : row[1])];
      });
      $("readinessCard").innerHTML += tiles(costRows);
    }
    metrics("riskCard", "Paper risk snapshot", data.risk, "portfolio", ["equity", "available_capital", "reserved_capital", "total_risk", "remaining_budget", "open_positions", "drawdown_percent", "realized_pnl"]);
    if (data.risk && Array.isArray(data.risk.per_runtime) && data.risk.per_runtime.length) {
      var riskRows = data.risk.per_runtime.slice(0, 50);
      var riskHtml = "<div class='mut' style='margin-top:10px'>Per-runtime risk diagnostics (showing " + esc(data.risk.displayed_runtime_count === undefined ? data.risk.per_runtime.length : data.risk.displayed_runtime_count) + " of " + esc(data.risk.total_runtime_count === undefined ? data.risk.per_runtime.length : data.risk.total_runtime_count) + ")</div><table><tr><th>Symbol / runtime</th><th>State / metrics</th><th>Drawdown</th><th>Drawdown %</th><th>Current risk</th><th>Exposure</th></tr>";
      riskRows.forEach(function (record) {
        record = record || {};
        function metric(value) { return value === null || value === undefined ? "Unavailable" : (typeof value === "number" ? fmtNum(value) : String(value)); }
        riskHtml += "<tr><td>" + esc(record.symbol || "Unknown") + "<div class='mut mono'>" + esc(record.runtime_key || "") + "</div></td><td>" + esc(record.runtime_state || "UNKNOWN") + " · " + esc(record.error || "AVAILABLE") + "</td><td>" + esc(metric(record.drawdown)) + "</td><td>" + esc(metric(record.drawdown_percent)) + "</td><td>" + esc(metric(record.current_risk)) + "</td><td>" + esc(metric(record.exposure)) + "</td></tr>";
      });
      riskHtml += "</table>";
      if (data.risk.truncated === true || data.risk.per_runtime.length > 50) riskHtml += "<div class='notice warn'>Risk rows are capped; availability counts cover all runtimes.</div>";
      if (data.risk.unavailable_state_count || data.risk.invalid_metric_count) riskHtml += "<div class='mut'>Unavailable account states: " + esc(data.risk.unavailable_state_count || 0) + " · Invalid risk records: " + esc(data.risk.invalid_metric_count || 0) + "</div>";
      $("riskCard").innerHTML += riskHtml;
    }
    metrics("performanceCard", "Paper performance", data.performance, "aggregate", ["total_trades", "wins", "losses", "breakeven", "win_rate", "net_profit", "profit_factor", "expectancy", "max_drawdown_percent"]);
    if (data.performance && Array.isArray(data.performance.active_per_runtime)) {
      var activeRows = data.performance.active_per_runtime;
      var activeHtml = "<div class='mut' style='margin-top:10px'>Active paper-session performance (showing " + esc(activeRows.length) + " of " + esc(data.performance.active_runtime_total_count === undefined ? activeRows.length : data.performance.active_runtime_total_count) + ")</div>";
      if (!activeRows.length) activeHtml += "<div class='mut'>No active runtime reports</div>";
      activeRows.slice(0, 50).forEach(function (record) {
        var report = record.report || {};
        function metric(value) { return value === null || value === undefined ? "Unavailable" : (typeof value === "number" ? fmtNum(value) : String(value)); }
        activeHtml += "<div class='card' style='margin:8px 0'><div class='row'><strong>" + esc(record.symbol || "Unknown") + "</strong><span class='badge'>" + esc(record.status || "UNAVAILABLE") + "</span></div><div class='mut mono'>" + esc(record.runtime_key || "") + "</div>";
        if (record.status === "AVAILABLE") activeHtml += tiles([["Closed trades", metric(report.total_trades)], ["Win rate", metric(report.win_rate)], ["Net profit", metric(report.net_profit)], ["Profit factor", metric(report.profit_factor)], ["Max drawdown %", metric(report.max_drawdown_percent)]]);
        else activeHtml += "<div class='mut'>" + esc(record.error || "Report unavailable") + "</div>";
        activeHtml += "</div>";
      });
      if (data.performance.active_runtime_truncated === true || activeRows.length > 50) activeHtml += "<div class='notice warn'>Active runtime reports are capped at the API boundary.</div>";
      $("performanceCard").innerHTML += activeHtml;
    }
    if (data.performance && Array.isArray(data.performance.retired_per_runtime)) {
      var retiredRows = data.performance.retired_per_runtime;
      var retiredHtml = "<div class='mut' style='margin-top:10px'>Retired paper-session performance (excluded from active aggregate; showing " + esc(retiredRows.length) + " of " + esc(data.performance.retired_runtime_total_count === undefined ? retiredRows.length : data.performance.retired_runtime_total_count) + ")</div>";
      if (!retiredRows.length) retiredHtml += "<div class='mut'>No retired runtime reports</div>";
      retiredRows.slice(0, 50).forEach(function (record) {
        var report = record.report || {};
        function metric(value) { return value === null || value === undefined ? "Unavailable" : (typeof value === "number" ? fmtNum(value) : String(value)); }
        retiredHtml += "<div class='card' style='margin:8px 0'><div class='row'><strong>" + esc(record.symbol || "Unknown") + "</strong><span class='badge'>" + esc(record.status || "UNAVAILABLE") + "</span></div><div class='mut mono'>" + esc(record.runtime_key || "") + "</div>";
        if (record.status === "AVAILABLE") retiredHtml += tiles([["Closed trades", metric(report.total_trades)], ["Win rate", metric(report.win_rate)], ["Net profit", metric(report.net_profit)], ["Profit factor", metric(report.profit_factor)], ["Max drawdown %", metric(report.max_drawdown_percent)]]);
        else retiredHtml += "<div class='mut'>" + esc(record.error || "Report unavailable") + "</div>";
        retiredHtml += "</div>";
      });
      if (data.performance.retired_runtime_truncated === true || retiredRows.length > 50) retiredHtml += "<div class='notice warn'>Retired runtime reports are capped at the API boundary.</div>";
      $("performanceCard").innerHTML += retiredHtml;
    }
    metrics("journalCard", "Paper journal", data.journal, "summary", ["opportunities", "closed_trade_count", "wins", "losses", "breakeven", "win_rate", "net_pnl", "pnl_observations"]);
    if (data.journal) {
      var note = "Storage: " + (data.journal.storage_backend || "UNAVAILABLE") + " · durable: " + (data.journal.durable === true ? "yes" : "no") + " · restart recovery: " + (data.journal.restart_recovery === true ? "yes" : "no");
      $("journalCard").innerHTML += "<div class=\"mut\" style=\"margin-top:8px\">" + esc(note) + "</div>";
    }
    renderStrategy(data.strategy);
  }

  function renderStrategy(strategy) {
    var node = $("strategyCard");
    if (!strategy || strategy.strategy_identity_status === undefined) {
      node.innerHTML = "<div class=\"mut\">Strategy identity and inventory unavailable</div>";
      return;
    }
    var core = strategy.strategy_core || {};
    var infra = strategy.runtime_infrastructure || {};
    var rows = [
      ["Identity status", strategy.strategy_identity_status],
      ["Strategy version", core.version], ["Strategy SHA-256", core.sha256],
      ["Runtime version", infra.version], ["Runtime SHA-256", infra.sha256],
      ["Active runtimes", strategy.active_runtime_count],
      ["Retired runtimes", strategy.retired_runtime_count],
      ["Live execution", strategy.live_execution === false ? "disabled" : "not verified"],
      ["Production ready", strategy.production_ready === true ? "yes" : "no"]
    ].filter(function (row) { return row[1] !== undefined && row[1] !== null; })
     .map(function (row) { return [row[0], String(row[1])]; });
    var html = tiles(rows);
    var inventory = Array.isArray(strategy.runtime_inventory) ? strategy.runtime_inventory : [];
    if (inventory.length) {
      html += "<div class=\"mut\" style=\"margin-top:10px\">Runtime inventory</div>";
      inventory.forEach(function (item) {
        html += "<div class=\"row\"><span class=\"k\">" + esc(item.symbol || "Unknown") + "</span><span class=\"v mono\">" + esc(item.runtime_state || "Unknown") + " · " + esc(item.runtime_type || "Runtime") + "</span></div>";
      });
    } else { html += "<div class=\"mut\" style=\"margin-top:8px\">No active or retired runtime inventory rows</div>"; }
    if (strategy.runtime_inventory_truncated) html += "<div class=\"notice warn\">Inventory limited to the first 50 runtime entries</div>";
    node.innerHTML = html;
  }

  function tiles(rows) {
    var s = "<div class='tiles'>";
    rows.forEach(function (r) {
      s += "<div class='tile'><div class='t'>" + esc(r[0]) + "</div>" +
           "<div class='n mono'>" + esc(r[1]) + "</div></div>";
    });
    return s + "</div>";
  }

  function renderAccount(app) {
    var a = app.account;
    if (!a) { $("accountCard").innerHTML = "<div class='spin'>Unavailable</div>"; return; }
    var shared = a.shared_capital || {};
    var accounts = Array.isArray(a.per_runtime) ? a.per_runtime : [];
    var activeCount = a.active_runtime_count === undefined ? accounts.filter(function (row) { return row && row.runtime_state === "ACTIVE"; }).length : a.active_runtime_count;
    var retiredCount = a.retired_runtime_count === undefined ? accounts.filter(function (row) { return row && row.runtime_state === "RETIRED"; }).length : a.retired_runtime_count;
    var html = rows([["Active balance total", fmtNum(a.sum_balance)], ["Active equity total", fmtNum(a.sum_equity)], ["Active runtime accounts", String(activeCount)], ["Retired runtime accounts", String(retiredCount)], ["Aggregate completeness", a.aggregate_status || "UNKNOWN"], ["Shared equity", fmtNum(shared.equity)], ["Open positions", fmtNum(shared.open_positions)], ["Current risk", fmtNum(shared.current_risk)], ["Current notional", fmtNum(shared.current_notional)], ["Realized P&L", fmtNum(shared.realized_pnl)], ["Drawdown %", fmtNum(shared.drawdown_percent)], ["Portfolio status", shared.last_reason || "No reported risk block"]]);
    if (accounts.length) {
      html += "<div class='mut' style='margin-top:10px'>Per-runtime account snapshots (showing " + esc(a.displayed_runtime_count === undefined ? accounts.length : a.displayed_runtime_count) + " of " + esc(a.total_runtime_count === undefined ? accounts.length : a.total_runtime_count) + ")</div>";
      accounts.slice(0, 50).forEach(function (record) {
        record = record || {};
        var account = record.account || {};
        var accountValues = record.metrics_available === false ? (record.error || "Metrics unavailable") : ("Balance " + fmtNum(account.balance) + " · Equity " + fmtNum(account.equity));
        html += "<div class='row'><span class='k'>" + esc(record.symbol || "Unknown symbol") + "<div class='mut mono'>" + esc(record.runtime_key || "") + " · " + esc(record.runtime_state || "UNKNOWN") + "</div></span><span class='v mono'>" + esc(accountValues) + "</span></div>";
      });
      if (a.truncated === true || accounts.length > 50) html += "<div class='notice warn'>Runtime account rows are capped; aggregate totals and availability counts cover all runtimes.</div>";
    } else {
      html += "<div class='mut'>No runtime account snapshots reported</div>";
    }
    if (a.unavailable_account_count || a.unavailable_metrics_count) html += "<div class='mut'>Unavailable accounts: " + esc(a.unavailable_account_count || 0) + " · Invalid metrics: " + esc(a.unavailable_metrics_count || 0) + "</div>";
    if (a.aggregate_status === "PARTIAL") html += "<div class='notice warn'>One or more active runtime account values were unavailable or non-finite; active totals are partial.</div>";
    $("accountCard").innerHTML = html;
  }

  function renderPositions(app) {
    var p = app.positions;
    if (!p) { $("positionsCard").innerHTML = "<div class='spin'>Unavailable</div>"; return; }
    var meta = p.__meta__ || {}, keys = Object.keys(p).filter(function (key) { return key !== "__meta__"; }).sort(), rowsOut = [], ledgerTotal = Number(meta.total_open_trade_count || 0), ledgerUnknown = Number(meta.unavailable_ledger_count || 0), currentPointers = Number(meta.current_trade_pointer_count || 0), retired = Number(meta.retired_runtime_count || 0), runtimeRows = [];
    keys.forEach(function (runtimeId) {
      var snapshot = p[runtimeId] || {}, symbol = snapshot.symbol || runtimeId;
      var trades = Array.isArray(snapshot.open_trades) ? snapshot.open_trades : [];
      if (runtimeRows.length < 50) runtimeRows.push({symbol: symbol, runtimeId: runtimeId, snapshot: snapshot});
      if (!trades.length && snapshot.current_trade && typeof snapshot.current_trade === "object") trades = [snapshot.current_trade];
      trades.forEach(function (trade) { if (trade && typeof trade === "object" && rowsOut.length < 100) rowsOut.push({symbol: symbol, runtimeId: runtimeId, trade: trade}); });
    });
    var ledgerLabel = String(ledgerTotal) + (ledgerUnknown ? " known · " + ledgerUnknown + " unavailable" : "");
    var runtimeLabel = String(keys.length) + " / " + String(meta.total_runtime_count === undefined ? keys.length : meta.total_runtime_count);
    var s = tiles([["Runtime records shown / total", runtimeLabel], ["Ledger open positions", ledgerLabel], ["Current trade pointers", String(currentPointers)], ["Retired runtimes", String(retired)]]);
    if (meta.runtime_truncated === true) s += "<div class='notice warn'>Runtime snapshot capped at the API boundary; totals still cover all runtimes.</div>";
    if (meta.open_trades_truncated === true) s += "<div class='notice warn'>Open-trade details are capped at the API boundary; the ledger count covers all available runtimes.</div>";
    s += "<div class='notice warn'>Paper positions shown from runtime ledgers where available. Unavailable ledgers are not counted as zero. This dashboard submits no exchange orders.</div>";
    if (runtimeRows.length) {
      s += "<div class='mut'>Runtime activity (first 50 records)</div><table><tr><th>Symbol / runtime key</th><th>Runtime</th><th>Processed bars</th><th>Ledger positions</th><th>Current trade pointer</th></tr>";
      runtimeRows.forEach(function (item) { var r = item.snapshot; s += "<tr><td>" + esc(item.symbol) + "<div class='mut mono'>" + esc(item.runtimeId) + "</div></td><td>" + (r.retired ? "Retired" : "Active") + "</td><td>" + esc(r.processed_bars == null ? "Unavailable" : r.processed_bars) + "</td><td>" + esc(r.ledger_status === "AVAILABLE" ? r.ledger_open_count : r.ledger_status || "Unavailable") + "</td><td>" + (r.has_current_trade ? "Present" : "None") + "</td></tr>"; });
      s += "</table>";
      if (keys.length > runtimeRows.length) s += "<div class='notice warn'>Runtime activity table limited to first 50 symbols</div>";
    }
    if (!rowsOut.length) { s += "<div class='mut'>No open positions reported by the runtime ledger</div>"; $("positionsCard").innerHTML = s; return; }
    s += "<div class='mut'>Displayed open paper positions: " + rowsOut.length + "</div><table><tr><th>Symbol / trade</th><th>Side / status</th><th>Qty</th><th>Entry</th><th>Stop</th><th>Target</th><th>P&amp;L</th></tr>";
    rowsOut.forEach(function (item) {
      var t = item.trade, qty = t.quantity !== undefined && t.quantity !== null ? t.quantity : t.qty;
      var identity = t.trade_id || t.setup_id || t.order_id || "";
      s += "<tr><td>" + esc(item.symbol) + "<div class='mut mono'>" + esc(item.runtimeId) + "</div>" + (identity ? "<div class='mut mono'>" + esc(identity) + "</div>" : "") + "</td><td>" + esc(t.direction || "Unavailable") + "<div class='mut'>" + esc(t.status || "OPEN (ledger)") + "</div></td><td>" + esc(fmtNum(qty)) + "</td><td>" + esc(fmtNum(t.entry)) + "</td><td>" + esc(fmtNum(t.stop_loss)) + "</td><td>" + esc(fmtNum(t.take_profit)) + "</td><td>" + esc(fmtNum(t.pnl)) + "</td></tr>";
    });
    s += "</table>";
    if (rowsOut.length >= 100) s += "<div class='notice warn'>Position display capped at 100 rows</div>";
    $("positionsCard").innerHTML = s;
  }

  function esc(s) {
    if (s === null || s === undefined) return "Unavailable";
    return String(s).replace(/[&<>"']/g, function (m) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m];
    });
  }
  function fmtNum(v) {
    if (v === null || v === undefined || v === "") return "Unavailable";
    var n = Number(v);
    if (isNaN(n)) return esc(v);
    if (Math.abs(n) >= 1000) return String(n.toFixed(2));
    return String(n);
  }
  function rows(rs) {
    var s = "";
    rs.forEach(function (r) {
      s += "<div class='row'><span class='k'>" + esc(r[0]) + "</span>" +
           "<span class='v mono'>" + esc(r[1]) + "</span></div>";
    });
    return s;
  }

  function poll() {
    if (!state.token) return;
    // Bind every response in this poll cycle to the credential that
    // initiated it. A logout or token replacement must not let an
    // in-flight request repaint the dashboard with stale-session data.
    var pollToken = state.token;
    var ok = false;
    var healthRequestStartedAt = Date.now();
    API.get("/health", pollToken)
      .then(function (r) {
        if (!state.token || state.token !== pollToken) return;
        var receivedAt = Date.now(), healthMeta = state.telemetryMeta.health || {};
        healthMeta.lastAttemptAt = receivedAt; healthMeta.lastDurationMs = receivedAt - healthRequestStartedAt;
        healthMeta.lastStatus = r && typeof r.status === "number" ? (r.status === 200 && r.body == null ? "EMPTY_BODY" : r.status) : "REQUEST_FAILED";
        if (healthMeta.lastStatus === 200) healthMeta.lastSuccessAt = receivedAt;
        state.telemetryMeta.health = healthMeta;
        if (r.status === 200 && r.body != null) {
          state.health = r.body;
          state.lastOk = Date.now();
          state.conn = "connected";
          ok = true;
        } else if (r.status === 401) {
          setToken("");
          if (state.pollTimer) clearInterval(state.pollTimer);
          if (state.extendedTimer) clearInterval(state.extendedTimer);
          if (state.telemetryTimer) clearInterval(state.telemetryTimer);
          state.pollTimer = null; state.extendedTimer = null; state.telemetryTimer = null;
          state.telemetry = { market: null, subscriptions: null, signals: null, orders: null, errors: null }; state.telemetryMeta = {};
          state.extended = { readiness: null, risk: null, performance: null, journal: null, strategy: null };
          state.role = null;
          show();
          return;
        } else {
          state.conn = "degraded";
        }
      })
      .catch(function () {
        if (!state.token || state.token !== pollToken) return;
        var failedAt = Date.now(), healthMeta = state.telemetryMeta.health || {};
        healthMeta.lastAttemptAt = failedAt; healthMeta.lastDurationMs = failedAt - healthRequestStartedAt; healthMeta.lastStatus = "REQUEST_FAILED";
        state.telemetryMeta.health = healthMeta; state.conn = "disconnected";
      })
      .then(function () {
        if (ok) {
          var coreStartedAt = {}, corePaths = ["/universe", "/account", "/positions"];
          var calls = corePaths.map(function (path) {
            coreStartedAt[path.slice(1)] = Date.now(); return API.get(path, pollToken);
          });
          return Promise.all(calls.map(function (p) { return p.catch(function () { return null; }); }));
        }
        return [null, null, null];
      })
      .then(function (res) {
        if (!state.token || state.token !== pollToken) return;
        if (ok && res) {
          var receivedAt = Date.now(), corePaths = ["universe", "account", "positions"];
          var coreSnapshotsHealthy = true;
          corePaths.forEach(function (key, i) {
            var result = res[i], record = state.telemetryMeta[key] || {};
            record.lastAttemptAt = receivedAt; record.lastDurationMs = receivedAt - coreStartedAt[key];
            record.lastStatus = result && typeof result.status === "number" ? (result.status === 200 && result.body == null ? "EMPTY_BODY" : result.status) : "REQUEST_FAILED";
            if (record.lastStatus === 200) record.lastSuccessAt = receivedAt;
            else coreSnapshotsHealthy = false;
            state.telemetryMeta[key] = record;
          });
          // A healthy /health response alone is not a healthy dashboard data
          // path. Mark the connection degraded if any core read snapshot is
          // missing, unauthorized, empty, or otherwise unsuccessful.
          state.conn = coreSnapshotsHealthy ? "connected" : "degraded";
          render({
            health: state.health,
            universe: res[0] && res[0].status === 200 ? res[0].body : null,
            account: res[1] && res[1].status === 200 ? res[1].body : null,
            positions: res[2] && res[2].status === 200 ? res[2].body : null,
            extended: state.extended
          });
        } else {
          render({ health: state.health, universe: null, account: null, positions: null, extended: state.extended });
        }
      });
  }

  function pollTelemetry() {
    if (!state.token || state.conn !== "connected") return;
    var token = state.token;
    if (state.telemetryInFlightToken === token) return;
    // Bind the in-flight guard to its owning login session. A late response
    // from a previous token must not block or clear a newer session's guard.
    state.telemetryInFlightToken = token;
    var paths = ["/market", "/subscriptions", "/signals", "/orders", "/errors"], telemetryStartedAt = {};
    Promise.all(paths.map(function (path) { telemetryStartedAt[path] = Date.now(); return API.get(path, token).catch(function () { return null; }); })).then(function (results) {
      if (!state.token || state.token !== token) return;
      var receivedAt = Date.now(); state.telemetryMeta = state.telemetryMeta || {};
      paths.forEach(function (path, i) {
        var key = path.slice(1), result = results[i], r = state.telemetryMeta[key] || {};
        r.lastAttemptAt = receivedAt; r.lastDurationMs = receivedAt - telemetryStartedAt[path]; r.lastStatus = result && typeof result.status === "number" ? (result.status === 200 && result.body == null ? "EMPTY_BODY" : result.status) : "REQUEST_FAILED";
        if (r.lastStatus === 200) r.lastSuccessAt = receivedAt;
        state.telemetryMeta[key] = r;
      });
      state.telemetry = {
        market: results[0] && results[0].status === 200 ? results[0].body : null,
        subscriptions: results[1] && results[1].status === 200 ? results[1].body : null,
        signals: results[2] && results[2].status === 200 ? results[2].body : null,
        orders: results[3] && results[3].status === 200 ? results[3].body : null,
        errors: results[4] && results[4].status === 200 ? results[4].body : null
      };
      renderMarket(state.telemetry.market);
      renderSubscriptions(state.telemetry.subscriptions);
      renderSignals(state.telemetry.signals);
      renderOrders(state.telemetry.orders);
      renderErrors(state.telemetry.errors);
    }).finally(function () {
      if (state.telemetryInFlightToken === token) state.telemetryInFlightToken = "";
    });
  }

  function pollExtended() {
    if (!state.token || state.conn !== "connected") return;
    var extendedToken = state.token;
    if (state.extendedInFlightToken === extendedToken) return;
    // Keep overlapping interval/kick polls from duplicating an extended snapshot.
    // A late request from an older token must not clear the newer session's guard.
    state.extendedInFlightToken = extendedToken;
    var extendedRequestStartedAt = Date.now();
    API.get("/remote-dashboard", extendedToken).then(function (result) {
      if (!state.token || state.token !== extendedToken) return;
      var receivedAt = Date.now(), record = state.telemetryMeta.extended || {};
      record.lastAttemptAt = receivedAt; record.lastDurationMs = receivedAt - extendedRequestStartedAt;
      record.lastStatus = result && typeof result.status === "number" ? (result.status === 200 && result.body == null ? "EMPTY_BODY" : result.status) : "REQUEST_FAILED";
      if (record.lastStatus === 200) record.lastSuccessAt = receivedAt;
      state.telemetryMeta.extended = record;
      var body = result && result.status === 200 && result.body != null ? result.body : null;
      state.extended = body ? {
        readiness: body.readiness || null,
        risk: body.risk || null,
        performance: body.performance || null,
        journal: body.journal || null,
        strategy: body.strategy || null
      } : { readiness: null, risk: null, performance: null, journal: null, strategy: null };
      renderExtended(state.extended);
    }).catch(function () {
      if (!state.token || state.token !== extendedToken) return;
      var failedAt = Date.now(), record = state.telemetryMeta.extended || {};
      record.lastAttemptAt = failedAt; record.lastDurationMs = failedAt - extendedRequestStartedAt; record.lastStatus = "REQUEST_FAILED";
      state.telemetryMeta.extended = record;
      state.extended = { readiness: null, risk: null, performance: null, journal: null, strategy: null };
      renderExtended(state.extended);
    }).finally(function () {
      if (state.extendedInFlightToken === extendedToken) state.extendedInFlightToken = "";
    });
  }

  function stopPolling() {
    if (state.pollTimer) clearInterval(state.pollTimer);
    if (state.telemetryTimer) clearInterval(state.telemetryTimer);
    if (state.extendedTimer) clearInterval(state.extendedTimer);
    if (state.extendedKickTimer) clearTimeout(state.extendedKickTimer);
    state.pollTimer = null;
    state.telemetryTimer = null;
    state.extendedTimer = null;
    state.extendedKickTimer = null;
  }

  function startPolling() {
    stopPolling();
    // Background tabs are not a reliable place to refresh operational
    // state. Resume with an immediate snapshot when the user returns.
    if (!state.token || document.hidden) return;
    poll();
    pollTelemetry();
    state.pollTimer = setInterval(poll, 5000);
    state.telemetryTimer = setInterval(pollTelemetry, 15000);
    state.extendedTimer = setInterval(pollExtended, 45000);
    state.extendedKickTimer = setTimeout(function () {
      state.extendedKickTimer = null;
      if (state.token && !document.hidden) pollExtended();
    }, 1500);
  }

  function doControl(command, btn) {
    if (!state.token || !state.role) return;
    var wasDisabled = btn.disabled;
    btn.disabled = true;
    API.post("/control", { command: command }, state.token)
      .then(function (r) {
        if (r.status !== 200) {
          alert("Command rejected: " + (r.body && r.body.detail ? r.body.detail : "forbidden"));
          return;
        }
        poll();
      })
      .catch(function (error) {
        var timedOut = error && error.name === "AbortError";
        alert(timedOut
          ? "No response within 12 seconds. The lifecycle command outcome may be unknown; inspect engine status before retrying."
          : "Command failed (network/denied). Confirm engine status before retrying.");
      })
      .finally(function () { if (!wasDisabled) btn.disabled = false; });
  }

  function show() {
    if (!state.token) {
      $("gate").style.display = "block";
      $("app").style.display = "none";
      $("connectBtn").focus();
      return;
    }
    $("gate").style.display = "none";
    $("app").style.display = "block";
    // The connect handler already verified /api/me before storing the
    // token. Reuse that authenticated role instead of racing a second
    // handshake against the first telemetry poll.
    renderHeader();
    startPolling();
  }

  function bind() {
    $("connectBtn").addEventListener("click", function () {
      var t = $("token").value.trim();
      var btn = $("connectBtn");
      var status = $("connectStatus");
      if (!t || btn.disabled) return;
      btn.disabled = true;
      status.textContent = "Verifying token with gateway…";
      status.className = "mut";
      API.get("/api/me", t).then(function (r) {
        if (r.status !== 200 || !r.body || ["VIEW", "CONTROL", "EMERGENCY"].indexOf(r.body.role) < 0) {
          setToken("");
          state.role = null;
          status.textContent = r.status === 401 ? "Authentication failed: token was not accepted." :
            (r.status === 403 ? "Access denied by gateway." : "Gateway verification failed (HTTP " + r.status + ").");
          status.className = "notice bad";
          return;
        }
        setToken(t);
        state.role = r.body.role;
        status.textContent = "Verified — " + state.role + " role. Loading server state…";
        status.className = "notice";
        $("token").value = "";
        show();
      }).catch(function (error) {
        setToken("");
        state.role = null;
        status.textContent = error && error.name === "AbortError"
          ? "Gateway verification timed out after 12 seconds. Check connectivity and retry."
          : "Cannot reach the gateway. Check the secure gateway URL and network, then retry.";
        status.className = "notice bad";
      }).finally(function () { btn.disabled = false; });
    });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) stopPolling();
      else if (state.token) startPolling();
    });
    // pagehide/pageshow also cover mobile navigation and back-forward
    // cache restores where visibility events alone are not sufficient.
    window.addEventListener("pagehide", stopPolling);
    window.addEventListener("pageshow", function () {
      if (!document.hidden && state.token) startPolling();
    });
    $("logout").addEventListener("click", function () {
      setToken("");
      $("token").value = "";
      $("connectStatus").textContent = "Disconnected — enter a role token to reconnect.";
      $("connectStatus").className = "mut";
      stopPolling();
      state.telemetry = { market: null, subscriptions: null, signals: null, orders: null, errors: null }; state.telemetryMeta = {};
      state.extended = { readiness: null, risk: null, performance: null, journal: null, strategy: null };
      state.role = null; state.health = null; state.lastOk = null; state.conn = "disconnected";
      show();
    });
    $("btnStart").addEventListener("click", function () { doControl("start", this); });
    $("btnStop").addEventListener("click", function () { doControl("stop", this); });
    $("btnRestart").addEventListener("click", function () { doControl("restart", this); });
    $("btnEmergency").addEventListener("click", function () { doControl("emergency_stop", this); });
  }

  document.addEventListener("DOMContentLoaded", function () {
    $("gatewayOrigin").textContent = window.location.origin;
    bind();
    show();
  });
})();
"""

HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>QuantEngine Remote</title>
  <link rel="manifest" href="/manifest.json">
  <link rel="stylesheet" href="/app.css">
</head>
<body>
  <div id="gate">
    <h1>QuantEngine Remote</h1>
    <p class="sub">Enter your remote gateway token to continue.</p>
    <div class="card">
      <input id="token" type="password" placeholder="Role token" autocomplete="off">
      <p class="mut" style="margin-top:8px">Connection target: this secure gateway (<span id="gatewayOrigin" class="mono"></span>).
      VIEW is read-only. CONTROL enables lifecycle controls; EMERGENCY enables emergency stop.
      The token stays in page memory only and is cleared on disconnect.</p>
      <div id="connectStatus" class="mut" role="status" aria-live="polite" style="margin-top:8px">Not connected</div>
      <button id="connectBtn" class="primary" style="width:100%;margin-top:10px">Verify and connect</button>
    </div>
  </div>

  <div id="app" style="display:none">
    <div class="bar">
      <div>
        <h1>QuantEngine</h1>
        <div class="bar">
          <span id="modeBadge" class="badge paper">PAPER</span>
          <span id="connBadge" class="badge conn">DISCONNECTED</span>
          <span id="roleBadge" class="badge state">no role</span>
        </div>
      </div>
      <button id="logout" class="btn">Disconnect</button>
    </div>

    <div class="card">
      <div class="row"><span class="k">Lifecycle</span><span id="lifecycleRow" class="v mono">Unavailable</span></div>
      <div class="row"><span class="k">Health response age</span><span id="freshRow" class="v mono">Unavailable</span></div>
      <div class="notice warn" style="margin-top:8px">Server state only. The client never computes its own
      P&amp;L/risk/position figures.</div>
    </div>

    <div id="healthCard" class="card"><div class="spin">Loading…</div></div>
    <div id="universeCard" class="card"></div>
    <div id="accountCard" class="card"></div>
    <div id="positionsCard" class="card"></div>
    <div id="marketCard" class="card"><div class="spin">Loading market state…</div></div>
    <div id="subscriptionsCard" class="card"><div class="spin">Loading subscriptions…</div></div>
    <div id="signalsCard" class="card"><div class="spin">Loading strategy signals…</div></div>
    <div id="ordersCard" class="card"><div class="spin">Loading paper order audit…</div></div>
    <div id="errorsCard" class="card"><div class="spin">Loading operational errors…</div></div>
    <div id="readinessCard" class="card"><div class="spin">Loading paper readiness…</div></div>
    <div id="riskCard" class="card"><div class="spin">Loading paper risk…</div></div>
    <div id="performanceCard" class="card"><div class="spin">Loading paper performance…</div></div>
    <div id="journalCard" class="card"><div class="spin">Loading paper journal…</div></div>
    <div id="strategyCard" class="card"><div class="spin">Loading strategy identity…</div></div>

    <div class="card">
      <div class="controls">
        <button id="btnStart" class="primary" disabled>Start</button>
        <button id="btnStop" disabled>Stop</button>
        <button id="btnRestart" disabled>Restart</button>
        <button id="btnEmergency" class="danger" disabled>Emergency Stop</button>
      </div>
      <p class="mut" style="margin-top:8px">Control requires the CONTROL role; Emergency Stop requires
      the EMERGENCY role. PAPER only.</p>
    </div>

    <div class="foot">QuantEngine remote dashboard — connection state and data are live from the server.</div>
  </div>

  <script src="/app.js"></script>
</body>
</html>
"""

MANIFEST = """{
  "name": "QuantEngine Remote",
  "short_name": "QuantEngine",
  "start_url": "/",
  "display": "standalone",
  "background_color": "#0e1117",
  "theme_color": "#0e1117"
}
"""

SW = """self.addEventListener('install', function (e) { self.skipWaiting(); });
self.addEventListener('activate', function (e) { self.clients.claim(); });
"""


_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/manifest.json": ("manifest.json", "application/manifest+json"),
    "/sw.js": ("sw.js", "application/javascript; charset=utf-8"),
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
}

_CONTENT = {
    "index.html": HTML,
    "app.css": CSS,
    "app.js": JS,
    "manifest.json": MANIFEST,
    "sw.js": SW,
    "favicon.ico": "",
}


def by_path(path):
    """Return the raw asset bytes for PATH, or None if unknown."""
    entry = _ASSETS.get(path)
    if entry is None:
        return None
    name, _ct = entry
    text = _CONTENT.get(name)
    if text is None:
        return None
    return text.encode("utf-8")


def content_type(path):
    entry = _ASSETS.get(path)
    return entry[1] if entry else "application/octet-stream"
