(function () {
  "use strict";

  // ---- constants and labels -------------------------------------------------------

  var SVG_NS = "http://www.w3.org/2000/svg";
  var RANGES = ["7d", "30d", "90d", "month", "all"];
  var SENDERS = ["all", "Arian", "Eddy", "Athena", "Leili"];
  var STATUSES = ["all", "active", "disabled", "finished"];
  var LEFT = ["all", "yes", "no"];
  var DEFAULTS = { range: "30d", sender: "all", campaign: "", status: "all", left: "all", icp: "" };
  var STATUS_WORDS = { active: "Active", disabled: "Disabled", finished: "Finished" };
  var REASONS = {
    no_such_mailbox: "No such mailbox", policy_block: "Blocked by the recipient's server",
    mail_loop: "Mail loop at the recipient's server", mailbox_full: "Mailbox full",
    unreachable: "Server unreachable", other: "Other"
  };
  var KINDS = { hard: "Bounced", soft: "Delayed" };
  var MATCHES = { message_id: "exact email", thread: "same thread", recipient: "matched by address only" };
  var CHANNELS = { gmail: "Email", linkedin_connect: "LinkedIn invite", linkedin_followup: "LinkedIn follow-up" };
  var MAILBOXES = { arian_boundera: "Arian's mailbox", eddy_boundera: "Eddy's mailbox" };
  var METRICS = {
    acceptance_rate: "Acceptance rate", linkedin_reply_rate: "LinkedIn reply rate",
    hard_bounce_rate: "Hard bounce rate", email_reply_rate: "Email reply rate"
  };
  var DIMENSIONS = { icp: "ICP", step: "Sequence step", variant: "Copy variant", sender: "Sender" };
  var BREAKDOWN_ROWS = 12;
  var SMALL_GROUP = 5;
  var ICP_KEY = /^[a-z0-9][a-z0-9._:-]{0,159}$/i;

  var state = {
    filters: readHash(),
    data: null,
    request: 0,
    breakdown: { dim: "icp", metric: "acceptance_rate" },
    sort: { key: "last_sent_on", dir: -1 },
    hidden: {}
  };
  var cards = {};

  // ---- small helpers ----------------------------------------------------------------

  function $(id) { return document.getElementById(id); }
  function has(map, key) { return Object.prototype.hasOwnProperty.call(map, key); }
  function label(map, value) { return has(map, value) ? map[value] : String(value); }
  function el(tag, text, cls) {
    var node = document.createElement(tag);
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    if (cls) { node.className = cls; }
    return node;
  }
  function svg(tag, attrs) {
    var node = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, String(attrs[k])); });
    return node;
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  function append(parent, children) {
    children.forEach(function (c) { if (c) { parent.appendChild(c); } });
    return parent;
  }

  var whole = new Intl.NumberFormat("en-US");
  var compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
  function big(v) { return v === null || v === undefined ? "–" : (Math.abs(v) >= 10000 ? compact.format(v) : whole.format(v)); }
  function pct(v) { return v === null || v === undefined ? "–" : v.toFixed(1) + "%"; }
  function plural(n, one, many) { return whole.format(n) + " " + (n === 1 ? one : many); }

  function localDate(iso) {
    var p = String(iso).slice(0, 10).split("-");
    return new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
  }
  function shortDate(iso) { return localDate(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" }); }
  function longDate(iso) { return localDate(iso).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric" }); }
  function bucketTitle(iso, bucket) { return bucket === "week" ? "Week of " + shortDate(iso) + ", " + localDate(iso).getFullYear() : longDate(iso); }
  function when(iso) {
    if (!iso) { return "never"; }
    var d = new Date(iso);
    return isNaN(d.getTime()) ? "unknown" : d.toLocaleString();
  }
  function stepName(r) {
    if (r.channel === "linkedin_connect") { return "LinkedIn invite"; }
    if (r.channel === "linkedin_followup") { return "LinkedIn follow-up " + (r.step + 1); }
    if (r.channel === "gmail") { return "Email " + (r.step + 1); }
    return label(CHANNELS, r.channel) + " " + (r.step + 1);
  }
  function reasonText(r) {
    var base = r.reason ? label(REASONS, r.reason) : "";
    if (r.status_code) { return base ? base + " (" + r.status_code + ")" : String(r.status_code); }
    return base;
  }

  // ---- filter state in the URL fragment ------------------------------------------------

  function readHash() {
    var params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    var f = {};
    Object.keys(DEFAULTS).forEach(function (k) { f[k] = params.get(k) || DEFAULTS[k]; });
    if (RANGES.indexOf(f.range) < 0) { f.range = DEFAULTS.range; }
    if (SENDERS.indexOf(f.sender) < 0) { f.sender = DEFAULTS.sender; }
    if (STATUSES.indexOf(f.status) < 0) { f.status = DEFAULTS.status; }
    if (LEFT.indexOf(f.left) < 0) { f.left = DEFAULTS.left; }
    if (!/^[0-9]{1,9}$/.test(f.campaign)) { f.campaign = ""; }
    if (f.icp && !ICP_KEY.test(f.icp)) { f.icp = ""; }
    return f;
  }

  function writeHash() {
    var params = new URLSearchParams();
    Object.keys(DEFAULTS).forEach(function (k) {
      if (state.filters[k] !== DEFAULTS[k] || k === "range") { params.set(k, state.filters[k]); }
    });
    history.replaceState(null, "", "#" + params.toString());
  }

  function setFilter(key, value) {
    state.filters[key] = value;
    writeHash();
    syncControls();
    load();
  }

  function syncControls() {
    $("f-range").value = state.filters.range;
    $("f-sender").value = state.filters.sender;
    $("f-status").value = state.filters.status;
    $("f-left").value = state.filters.left;
    selectIfListed($("f-campaign"), state.filters.campaign);
    selectIfListed($("f-icp"), state.filters.icp);
  }

  function selectIfListed(select, value) {
    var listed = Array.prototype.some.call(select.options, function (o) { return o.value === value; });
    select.value = listed ? value : "";
  }

  // a selected campaign or ICP that the new sender/status no longer offers is cleared
  function dropStaleFilters(filters) {
    var stale = false;
    if (state.filters.campaign && !filters.campaign_options.some(function (o) { return String(o.id) === state.filters.campaign; })) {
      // the ICP options of this response were narrowed by the stale campaign: judge the ICP on the next one
      state.filters.campaign = "";
      stale = true;
    } else if (state.filters.icp && filters.icp_options.indexOf(state.filters.icp) < 0) {
      state.filters.icp = "";
      stale = true;
    }
    if (stale) { writeHash(); }
    return stale;
  }

  function fillOptions(filters) {
    var campaign = $("f-campaign"), icp = $("f-icp");
    while (campaign.options.length > 1) { campaign.remove(1); }
    filters.campaign_options.forEach(function (o) {
      campaign.appendChild(new Option(o.name + " · " + o.sender + " · " + label(STATUS_WORDS, o.status), String(o.id)));
    });
    while (icp.options.length > 1) { icp.remove(1); }
    filters.icp_options.forEach(function (key) { icp.appendChild(new Option(key, key)); });
    syncControls();
  }

  // ---- tooltip -----------------------------------------------------------------------

  var tip = $("tooltip");
  function showTip(title, rows, x, y) {
    clear(tip);
    if (title) { tip.appendChild(el("div", title, "tooltip-title")); }
    rows.forEach(function (r) {
      var row = el("div", null, "tooltip-row");
      if (r.color) {
        var key = el("span", null, "key-line");
        key.style.background = r.color;
        row.appendChild(key);
      }
      row.appendChild(el("b", r.value));
      if (r.label) { row.appendChild(el("span", r.label)); }
      tip.appendChild(row);
    });
    tip.hidden = false;
    var w = tip.offsetWidth, h = tip.offsetHeight;
    var left = Math.min(x + 14, window.innerWidth - w - 8);
    var top = y + 14 + h > window.innerHeight ? y - h - 10 : y + 14;
    tip.style.left = Math.max(8, left) + "px";
    tip.style.top = Math.max(8, top) + "px";
  }
  function hideTip() { tip.hidden = true; }
  function tipAt(node, title, rows) {
    var box = node.getBoundingClientRect();
    showTip(title, rows, box.left + box.width / 2, box.top + box.height / 2);
  }
  function hoverable(node, title, rows) {
    node.tabIndex = 0;
    node.addEventListener("pointermove", function (e) { showTip(title, rows(), e.clientX, e.clientY); });
    node.addEventListener("pointerleave", hideTip);
    node.addEventListener("focus", function () { tipAt(node, title, rows()); });
    node.addEventListener("blur", hideTip);
  }

  // ---- cards --------------------------------------------------------------------------

  function makeCard(key, title, desc, opts) {
    opts = opts || {};
    var root = el("section", null, "card" + (opts.wide ? " span-2" : ""));
    root.setAttribute("aria-labelledby", "card-" + key);
    var head = el("div", null, "card-head");
    var text = el("div");
    var h = el("h2", title);
    h.id = "card-" + key;
    text.appendChild(h);
    var p = el("p", desc, "card-desc");
    text.appendChild(p);
    head.appendChild(text);
    var tools = el("div", null, "card-tools");
    head.appendChild(tools);
    root.appendChild(head);
    var view = el("div"), table = el("div", null, "table-wrap"), note = el("div");
    table.hidden = true;
    append(root, [view, table, note]);
    var card = { root: root, tools: tools, view: view, table: table, note: note, desc: p, showTable: false, tableBuilder: null };
    if (opts.toggle !== false) {
      var toggle = el("button", "Show as table", "toggle");
      toggle.type = "button";
      toggle.setAttribute("aria-pressed", "false");
      toggle.addEventListener("click", function () {
        card.showTable = !card.showTable;
        toggle.setAttribute("aria-pressed", String(card.showTable));
        toggle.textContent = card.showTable ? "Show as chart" : "Show as table";
        paintTable(card);
      });
      tools.appendChild(toggle);
    }
    cards[key] = card;
    return card;
  }

  function paintTable(card) {
    card.view.hidden = card.showTable;
    card.table.hidden = !card.showTable;
    clear(card.table);
    if (card.showTable && card.tableBuilder) { card.table.appendChild(card.tableBuilder()); }
  }

  function setCard(card, build, tableBuilder, note) {
    clear(card.view);
    clear(card.note);
    build(card.view);
    card.tableBuilder = tableBuilder;
    if (note) { card.note.appendChild(el("p", note, "card-note")); }
    paintTable(card);
  }

  function dataTable(headers, rows, numeric) {
    var t = el("table", null, "data"), thead = el("thead"), head = el("tr"), body = el("tbody");
    headers.forEach(function (h, i) { head.appendChild(el("th", h, numeric && numeric[i] ? "num" : null)); });
    thead.appendChild(head);
    rows.forEach(function (row) {
      var tr = el("tr");
      row.forEach(function (cell, i) { tr.appendChild(el("td", cell, numeric && numeric[i] ? "num" : null)); });
      body.appendChild(tr);
    });
    return append(t, [thead, body]);
  }

  function empty(text) { return el("p", text, "empty"); }

  // ---- stat tiles ---------------------------------------------------------------------

  var TILES = [
    { key: "invites", label: "Invites sent", kind: "count", series: "invites", spark: "invites sent", up: "good" },
    { key: "acceptance_rate", label: "Acceptance rate", kind: "rate", series: "acceptances", spark: "acceptances", up: "good",
      detail: function (f) { return whole.format(f.linkedin.accepted) + " of " + whole.format(f.linkedin.invited) + " invited"; } },
    { key: "linkedin_reply_rate", label: "LinkedIn reply rate", kind: "rate", series: "linkedin_replies", spark: "LinkedIn replies", up: "good",
      detail: function (f) { return whole.format(f.linkedin.replied) + " of " + whole.format(f.linkedin.accepted) + " accepted"; } },
    { key: "people_emailed", label: "People emailed", kind: "count", series: "people_emailed", spark: "people emailed for the first time", up: "good",
      detail: function (f) { return "of " + whole.format(f.email.reached) + " who reached email"; } },
    { key: "hard_bounce_rate", label: "Hard bounce rate", kind: "rate", series: "hard_bounces", spark: "hard bounces", up: "bad",
      detail: function (f) { return whole.format(f.email.hard_bounced) + " of " + whole.format(f.email.emailed) + " emailed"; } },
    { key: "email_reply_rate", label: "Email reply rate", kind: "rate", series: "email_replies", spark: "email replies", up: "good",
      detail: function (f) { return whole.format(f.email.replied) + " of " + whole.format(f.email.emailed) + " emailed"; } }
  ];

  function delta(tile, current, previous) {
    var node = el("div", null, "delta");
    if (previous === null) { node.className += " flat"; return node; }
    var change, text;
    if (tile.kind === "rate") {
      if (current[tile.key] === null || previous[tile.key] === null) {
        node.textContent = "–";
        node.className += " flat";
        return node;
      }
      change = Math.round((current[tile.key] - previous[tile.key]) * 10) / 10;
      text = Math.abs(change).toFixed(1).replace(/\.0$/, "") + " pts";
    } else {
      var before = previous[tile.key], now = current[tile.key];
      change = now - before;
      if (before === 0) { text = change === 0 ? "" : whole.format(Math.abs(change)) + " new"; }
      else { text = Math.round(Math.abs(change) / before * 100) + "%"; }
    }
    if (change === 0) { node.textContent = "No change"; node.className += " flat"; return node; }
    var up = change > 0;
    var good = (tile.up === "good") === up;
    node.textContent = (up ? "▲ +" : "▼ −") + text;
    node.className += good ? " good" : " bad";
    node.setAttribute("aria-label", (up ? "Up " : "Down ") + text + " against the previous period" + (good ? ", an improvement" : ", a worsening"));
    return node;
  }

  function sparkSummary(values, bucket, noun) {
    var unit = bucket === "week" ? "Weekly " : "Daily ";
    if (!values.length) { return unit + noun + ": no data"; }
    return unit + noun + ": first " + whole.format(values[0]) + ", last " + whole.format(values[values.length - 1]) +
      ", highest " + whole.format(Math.max.apply(null, values));
  }

  function sparkline(values, buckets, bucket, noun, w) {
    var h = 34, pad = 4, summary = sparkSummary(values, bucket, noun);
    var box = svg("svg", { viewBox: "0 0 " + w + " " + h, class: "spark", role: "img", "aria-label": summary });
    var title = svg("title");
    title.textContent = summary;
    box.appendChild(title);
    if (!values.some(function (v) { return v > 0; })) { return box; }
    var max = Math.max.apply(null, values.concat([1]));
    var step = values.length > 1 ? (w - 2 * pad) / (values.length - 1) : 0;
    var x = function (i) { return values.length > 1 ? pad + i * step : w / 2; };
    var y = function (v) { return h - pad - (v / max) * (h - 2 * pad); };
    var d = values.map(function (v, i) { return (i ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1); }).join(" ");
    box.appendChild(svg("path", { d: d, fill: "none", stroke: "var(--muted)", "stroke-width": 1.5, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    var last = values.length - 1;
    var dot = svg("circle", { cx: x(last), cy: y(values[last]), r: 4, fill: "var(--series-1)", stroke: "var(--surface)", "stroke-width": 2 });
    box.appendChild(dot);
    var cursor = svg("line", { y1: 0, y2: h, stroke: "var(--axis)", "stroke-width": 1, visibility: "hidden" });
    box.appendChild(cursor);
    box.addEventListener("pointermove", function (e) {
      var r = box.getBoundingClientRect();
      var i = Math.max(0, Math.min(last, Math.round(((e.clientX - r.left) / r.width * w - pad) / (step || 1))));
      cursor.setAttribute("x1", x(i)); cursor.setAttribute("x2", x(i)); cursor.setAttribute("visibility", "visible");
      showTip(bucketTitle(buckets[i], bucket), [{ value: whole.format(values[i]), label: noun }], e.clientX, e.clientY);
    });
    box.addEventListener("pointerleave", function () { cursor.setAttribute("visibility", "hidden"); hideTip(); });
    return box;
  }

  function kpiTable(data) {
    var s = data.series;
    return dataTable([data.filters.bucket === "week" ? "Week of" : "Day"].concat(TILES.map(function (t) { return t.spark.charAt(0).toUpperCase() + t.spark.slice(1); })),
      s.buckets.map(function (b, i) { return [b].concat(TILES.map(function (t) { return whole.format(s[t.series][i]); })); }),
      [false].concat(TILES.map(function () { return true; })));
  }

  function renderKpis(data) {
    var box = cards.kpis;
    clear(box);
    var k = data.kpis, f = data.funnels;
    cards.kpiCaption.textContent = k.previous
      ? "Arrows compare with the previous period of the same length."
      : "All time: no earlier period to compare with.";
    cards.kpiTable.builder = function () { return kpiTable(data); };
    cards.kpiTable.paint();
    TILES.forEach(function (t) {
      var tile = el("div", null, "tile");
      tile.appendChild(el("div", t.label, "tile-label"));
      var value = k.current[t.key];
      tile.appendChild(el("div", t.kind === "rate" ? pct(value) : big(value), "tile-value"));
      tile.appendChild(el("div", t.detail ? t.detail(f) : "", "tile-detail"));
      tile.appendChild(delta(t, k.current, k.previous));
      var holder = el("div", null, "spark-box");
      tile.appendChild(holder);
      box.appendChild(tile);
      holder.appendChild(sparkline(data.series[t.series], data.series.buckets, data.filters.bucket, t.spark,
        Math.max(60, holder.clientWidth || 140)));
    });
  }

  // ---- funnels ---------------------------------------------------------------------------

  function funnel(view, steps) {
    var first = steps[0].value;
    if (!first) { view.appendChild(empty("Nobody started this funnel in this period.")); return; }
    steps.forEach(function (s, i) {
      if (i > 0) {
        var prev = steps[i - 1].value;
        var kept = prev ? s.value / prev * 100 : null;
        var between = el("div", null, "funnel-between");
        between.textContent = prev
          ? "↓ " + pct(Math.round(kept * 10) / 10) + " converted · " + whole.format(prev - s.value) + " dropped off"
          : "↓ nobody to convert";
        view.appendChild(between);
      }
      var share = Math.round(s.value / first * 1000) / 10;
      var row = el("div", null, "funnel-step");
      var top = el("div", null, "funnel-top");
      top.appendChild(el("span", s.name, "funnel-name"));
      var figure = el("span", null, "funnel-figure");
      figure.appendChild(el("b", whole.format(s.value)));
      figure.appendChild(el("span", " · " + pct(share)));
      top.appendChild(figure);
      row.appendChild(top);
      var track = el("div", null, "funnel-track");
      var fill = el("div", null, "funnel-fill");
      fill.style.width = Math.max(0, Math.min(100, share)) + "%";
      fill.style.background = "var(" + s.color + ")";
      track.appendChild(fill);
      row.appendChild(track);
      if (s.sub) { row.appendChild(el("div", s.sub, "funnel-sub")); }
      hoverable(row, s.name, function () {
        var rows = [{ value: whole.format(s.value), label: "people", color: "var(" + s.color + ")" },
          { value: pct(share), label: "of " + steps[0].name.toLowerCase() }];
        if (i > 0 && steps[i - 1].value) {
          rows.push({ value: pct(Math.round(s.value / steps[i - 1].value * 1000) / 10), label: "of the step before" });
        }
        return rows;
      });
      view.appendChild(row);
    });
  }

  function funnelTable(steps) {
    return function () {
      var first = steps[0].value;
      return dataTable(["Step", "People", "% of first step", "% of step before"], steps.map(function (s, i) {
        var prev = i ? steps[i - 1].value : null;
        return [s.name, whole.format(s.value), first ? pct(Math.round(s.value / first * 1000) / 10) : "–",
          i === 0 ? "–" : (prev ? pct(Math.round(s.value / prev * 1000) / 10) : "–")];
      }), [false, true, true, true]);
    };
  }

  function renderFunnels(data) {
    var li = data.funnels.linkedin, em = data.funnels.email;
    var liSteps = [
      { name: "Invited", value: li.invited, color: "--ramp-1" },
      { name: "Accepted", value: li.accepted, color: "--ramp-3" },
      { name: "Replied", value: li.replied, color: "--ramp-5" }
    ];
    setCard(cards.linkedin, function (v) { funnel(v, liSteps); }, funnelTable(liSteps));

    var missing = em.reached - em.found;
    var emSteps = [
      { name: "Reached email stage", value: em.reached, color: "--ramp-1" },
      { name: "Address found (inferred)", value: em.found, color: "--ramp-2",
        sub: missing ? "Without an address: " + whole.format(em.not_found) + " not found, " + whole.format(em.no_answer) + " no answer yet" : "" },
      { name: "Emailed", value: em.emailed, color: "--ramp-3" },
      { name: "Delivered", value: em.delivered, color: "--ramp-4", sub: em.hard_bounced ? whole.format(em.hard_bounced) + " hard-bounced" : "" },
      { name: "Replied", value: em.replied, color: "--ramp-5" }
    ];
    var note = data.excluded_unbound
      ? "Emailed onward leaves out " + plural(data.excluded_unbound, "older campaign", "older campaigns") +
        " whose emails are not tracked per campaign."
      : "";
    setCard(cards.email, function (v) { funnel(v, emSteps); }, funnelTable(emSteps), note);
  }

  // ---- line charts ----------------------------------------------------------------------

  function niceMax(v) {
    var raw = Math.max(1, v / 4);
    var mag = Math.pow(10, Math.floor(Math.log10(raw)));
    var steps = [1, 2, 5, 10];
    for (var i = 0; i < steps.length; i++) { if (steps[i] * mag >= raw) { return 4 * steps[i] * mag; } }
    return 40 * mag;
  }

  function lineChart(view, key, series, buckets, bucket, emptyText) {
    var total = series.reduce(function (sum, s) { return sum + s.values.reduce(function (a, b) { return a + b; }, 0); }, 0);
    if (!buckets.length || !total) { view.appendChild(empty(emptyText)); return; }
    var hidden = state.hidden[key] = state.hidden[key] || {};
    var legend = el("div", null, "legend");
    legend.setAttribute("role", "group");
    legend.setAttribute("aria-label", "Show or hide a line");
    var holder = el("div", null, "chart");
    var buttons = series.map(function (s) {
      var item = el("button", null, "legend-item"), swatch = el("span", null, "key-line");
      item.type = "button";
      swatch.style.background = "var(" + s.color + ")";
      append(item, [swatch, el("span", s.label)]);
      item.addEventListener("click", function () {
        var visible = series.filter(function (x) { return !hidden[x.label]; }).length;
        if (!hidden[s.label] && visible === 1) { return; }  // at least one line stays
        hidden[s.label] = !hidden[s.label];
        paint();
      });
      legend.appendChild(item);
      return item;
    });
    append(view, [legend, holder]);

    function paint() {
      series.forEach(function (s, i) {
        buttons[i].setAttribute("aria-pressed", String(!hidden[s.label]));
        buttons[i].title = hidden[s.label] ? "Show " + s.label : "Hide " + s.label;
      });
      clear(holder);
      hideTip();
      drawLines(holder, series.filter(function (s) { return !hidden[s.label]; }), buckets, bucket);
    }
    paint();
  }

  function drawLines(holder, series, buckets, bucket) {
    var width = Math.max(260, holder.clientWidth || 600);
    var height = 230, plotTop = 10, axisBand = 26;
    var endRoom = width >= 460 ? 96 : 12;
    var left = 40, right = width - endRoom, bottom = height - axisBand;
    var max = niceMax(Math.max.apply(null, series.map(function (s) { return Math.max.apply(null, s.values); })));
    var n = buckets.length;
    var x = function (i) { return n > 1 ? left + i * (right - left) / (n - 1) : (left + right) / 2; };
    var y = function (v) { return bottom - v / max * (bottom - plotTop); };
    var root = svg("svg", { viewBox: "0 0 " + width + " " + height, height: height, role: "img", tabindex: 0,
      "aria-label": series.map(function (s) { return s.label; }).join(", ") + " by " + bucket + ". Use the arrow keys to read values." });

    for (var t = 0; t <= 4; t++) {
      var v = max * t / 4, yy = y(v);
      root.appendChild(svg("line", { x1: left, x2: right, y1: yy, y2: yy, stroke: t === 0 ? "var(--axis)" : "var(--grid)", "stroke-width": 1, "shape-rendering": "crispEdges" }));
      var tick = svg("text", { x: left - 6, y: yy + 4, "text-anchor": "end", class: "axis-text" });
      tick.textContent = v >= 10000 ? compact.format(v) : whole.format(v);
      root.appendChild(tick);
    }
    var labelEvery = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((right - left) / 70))));
    for (var i = 0; i < n; i += labelEvery) {
      var xt = svg("text", { x: x(i), y: height - 8, "text-anchor": n === 1 ? "middle" : (i === 0 ? "start" : "middle"), class: "axis-text" });
      xt.textContent = shortDate(buckets[i]);
      root.appendChild(xt);
    }

    if (n > 1) {
      series.forEach(function (s) {
        var d = s.values.map(function (val, k) { return (k ? "L" : "M") + x(k).toFixed(1) + " " + y(val).toFixed(1); }).join(" ");
        root.appendChild(svg("path", { d: d, fill: "none", stroke: "var(" + s.color + ")", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
      });
    }
    // end markers with a surface ring, then direct labels only when they do not collide
    var ends = series.map(function (s) { return { s: s, y: y(s.values[n - 1]) }; });
    ends.forEach(function (e) {
      root.appendChild(svg("circle", { cx: x(n - 1), cy: e.y, r: 4, fill: "var(" + e.s.color + ")", stroke: "var(--surface)", "stroke-width": 2 }));
    });
    var sorted = ends.slice().sort(function (a, b) { return a.y - b.y; });
    var collide = sorted.some(function (e, k) { return k > 0 && e.y - sorted[k - 1].y < 14; });
    if (endRoom > 20 && !collide) {
      ends.forEach(function (e) {
        var text = svg("text", { x: x(n - 1) + 9, y: e.y + 4, class: "end-label" });
        text.textContent = e.s.label;
        root.appendChild(text);
      });
    }

    var cross = svg("line", { y1: plotTop, y2: bottom, stroke: "var(--axis)", "stroke-width": 1, visibility: "hidden", "shape-rendering": "crispEdges" });
    root.appendChild(cross);
    var dots = series.map(function (s) {
      var dot = svg("circle", { r: 4, fill: "var(" + s.color + ")", stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" });
      root.appendChild(dot);
      return dot;
    });
    var hit = svg("rect", { x: left - 8, y: 0, width: right - left + 16, height: bottom, fill: "transparent" });
    root.appendChild(hit);
    var current = n - 1;

    function show(i, cx, cy) {
      current = i;
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      dots.forEach(function (dot, k) {
        dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(series[k].values[i])); dot.setAttribute("visibility", "visible");
      });
      var rows = series.map(function (s) { return { value: whole.format(s.values[i]), label: s.label, color: "var(" + s.color + ")" }; });
      if (cx === undefined) {
        var box = root.getBoundingClientRect();
        cx = box.left + x(i) / width * box.width;
        cy = box.top + plotTop + 10;
      }
      showTip(bucketTitle(buckets[i], bucket), rows, cx, cy);
    }
    function hide() {
      cross.setAttribute("visibility", "hidden");
      dots.forEach(function (dot) { dot.setAttribute("visibility", "hidden"); });
      hideTip();
    }
    root.addEventListener("pointermove", function (e) {
      var box = root.getBoundingClientRect();
      var px = (e.clientX - box.left) / box.width * width;
      var i = n > 1 ? Math.round((px - left) / ((right - left) / (n - 1))) : 0;
      show(Math.max(0, Math.min(n - 1, i)), e.clientX, e.clientY);
    });
    root.addEventListener("pointerleave", hide);
    root.addEventListener("focus", function () { show(current); });
    root.addEventListener("blur", hide);
    root.addEventListener("keydown", function (e) {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        show(Math.max(0, Math.min(n - 1, current + (e.key === "ArrowLeft" ? -1 : 1))));
      } else if (e.key === "Escape") { hide(); }
    });
    holder.appendChild(root);
  }

  function seriesTable(series, buckets, bucket) {
    return function () {
      return dataTable([bucket === "week" ? "Week of" : "Day"].concat(series.map(function (s) { return s.label; })),
        buckets.map(function (b, i) { return [b].concat(series.map(function (s) { return whole.format(s.values[i]); })); }),
        [false].concat(series.map(function () { return true; })));
    };
  }

  function renderSeries(data) {
    var s = data.series, b = data.filters.bucket;
    var outreach = [
      { label: "Invites sent", values: s.invites, color: "--series-1" },
      { label: "Acceptances", values: s.acceptances, color: "--series-2" },
      { label: "Emails sent", values: s.emails_sent, color: "--series-3" }
    ];
    var responses = [
      { label: "LinkedIn replies", values: s.linkedin_replies, color: "--series-1" },
      { label: "Email replies", values: s.email_replies, color: "--series-2" },
      { label: "Hard bounces", values: s.hard_bounces, color: "--series-3" }
    ];
    var unit = b === "week" ? "Per week" : "Per day", timing = b === "week" ? "in the week" : "on the day";
    cards.outreach.desc.textContent = unit + ": invitations sent, invitations accepted and emails sent, counted " + timing + " they happened.";
    cards.responses.desc.textContent = unit + ": people who first replied on LinkedIn or by email, and people whose email hard-bounced.";
    setCard(cards.outreach, function (v) { lineChart(v, "outreach", outreach, s.buckets, b, "No outreach in this period."); }, seriesTable(outreach, s.buckets, b));
    setCard(cards.responses, function (v) { lineChart(v, "responses", responses, s.buckets, b, "No replies or bounces in this period."); }, seriesTable(responses, s.buckets, b));
  }

  // ---- ranked bars ----------------------------------------------------------------------

  function rankedBars(view, rows, maxValue) {
    var grid = el("div", null, "bars");
    rows.forEach(function (r) {
      var name = el("div", r.name, "bar-name");
      name.title = r.name;
      var cell = el("div", null, "bar-cell");
      var bar = el("div", null, "bar");
      var share = maxValue ? r.value / maxValue : 0;
      bar.style.width = "calc((100% - 120px) * " + share.toFixed(4) + ")";
      if (!r.value) { bar.style.width = "0"; }
      var value = el("div", null, "bar-value");
      value.appendChild(document.createTextNode(r.text));
      if (r.extra) { value.appendChild(el("span", " " + r.extra)); }
      append(cell, [bar, value]);
      hoverable(cell, r.name, function () { return r.tip; });
      append(grid, [name, cell]);
    });
    view.appendChild(grid);
  }

  function breakdownName(dim, r) {
    if (dim === "icp") { return r.icp === null ? "No audience (older campaigns)" : r.icp; }
    if (dim === "sender") { return r.sender; }
    if (dim === "step") { return stepName(r); }
    return stepName(r) + " · " + r.variant;
  }

  function byRate(a, b) {
    if (a.rate === null) { return b.rate === null ? b.n - a.n : 1; }
    if (b.rate === null) { return -1; }
    return b.rate - a.rate || b.n - a.n;
  }

  function breakdownRows(data) {
    var dim = state.breakdown.dim, metric = state.breakdown.metric;
    return data.breakdowns[dim].filter(function (r) { return r.metrics[metric] !== null; }).map(function (r) {
      var m = r.metrics[metric];
      return { name: breakdownName(dim, r), rate: m.rate, count: m.count, n: m.n };
    }).sort(byRate);
  }

  // groups with fewer than SMALL_GROUP people behind the rate become one "Other" row at the bottom
  function foldSmall(rows) {
    var big = rows.filter(function (r) { return r.n >= SMALL_GROUP; });
    var small = rows.filter(function (r) { return r.n < SMALL_GROUP; });
    if (!small.length) { return { big: big, other: null }; }
    var count = small.reduce(function (a, r) { return a + r.count; }, 0), n = small.reduce(function (a, r) { return a + r.n; }, 0);
    return {
      big: big,
      other: { name: "Other (" + plural(small.length, "small group", "small groups") + ")", count: count, n: n,
        rate: n ? Math.round(count / n * 1000) / 10 : null }
    };
  }

  function renderBreakdown(data) {
    var card = cards.breakdown, dim = state.breakdown.dim, metric = state.breakdown.metric;
    var rows = breakdownRows(data);
    var folded = foldSmall(rows);
    var unbound = data.excluded_unbound;
    var note = (dim === "step" || dim === "variant") && unbound
      ? "Steps and copy variants exist only for version-bound campaigns; " + plural(unbound, "older campaign", "older campaigns") + " in this view are not included."
      : "";
    if (folded.big.length > BREAKDOWN_ROWS) {
      note = (note ? note + " " : "") + "Showing the top " + BREAKDOWN_ROWS + " of " + folded.big.length +
        " groups with at least " + SMALL_GROUP + " people; the table lists every group.";
    } else if (folded.other) {
      note = (note ? note + " " : "") + "Groups with fewer than " + SMALL_GROUP + " people are combined in Other; the table lists every group.";
    }
    setCard(card, function (v) {
      if (!rows.length) { v.appendChild(empty("No people in this period for " + METRICS[metric].toLowerCase() + ".")); return; }
      var shown = folded.big.slice(0, BREAKDOWN_ROWS).concat(folded.other ? [folded.other] : []);
      var max = Math.max.apply(null, shown.map(function (r) { return r.rate || 0; }));
      rankedBars(v, shown.map(function (r) {
        return {
          name: r.name, value: r.rate || 0, text: pct(r.rate), extra: "· n " + whole.format(r.n),
          tip: [{ value: pct(r.rate), label: METRICS[metric].toLowerCase() }, { value: whole.format(r.count) + " of " + whole.format(r.n), label: "people" }]
        };
      }), max);
    }, function () {
      return dataTable([DIMENSIONS[dim], METRICS[metric], "People", "Out of"], rows.map(function (r) {
        return [r.name, pct(r.rate), whole.format(r.count), whole.format(r.n)];
      }), [false, true, true, true]);
    }, note);
  }

  function renderReasons(data) {
    var rows = data.bounce_reasons;
    var max = rows.length ? rows[0].people : 0;
    var totalPeople = rows.reduce(function (a, r) { return a + r.people; }, 0);
    setCard(cards.reasons, function (v) {
      if (!rows.length) { v.appendChild(empty("No hard bounces in this period.")); return; }
      rankedBars(v, rows.map(function (r) {
        return {
          name: label(REASONS, r.reason), value: r.people, text: whole.format(r.people), extra: "· " + pct(Math.round(r.people / totalPeople * 1000) / 10),
          tip: [{ value: whole.format(r.people), label: r.people === 1 ? "person" : "people" }]
        };
      }), max);
    }, function () {
      return dataTable(["Reason", "People"], rows.map(function (r) { return [label(REASONS, r.reason), whole.format(r.people)]; }), [false, true]);
    });
  }

  // ---- campaigns compared ------------------------------------------------------------

  var COLUMNS = [
    { key: "name", label: "Campaign", type: "text" },
    { key: "sender", label: "Sender", type: "text" },
    { key: "status", label: "Status", type: "text" },
    { key: "created_on", label: "Created", type: "date" },
    { key: "updated_on", label: "Updated", type: "date" },
    { key: "started_on", label: "Started", type: "date" },
    { key: "last_sent_on", label: "Last send", type: "date" },
    { key: "left_to_contact", label: "Left to contact", type: "count" },
    { key: "invited", label: "Invited", type: "count" },
    { key: "accepted_pct", label: "Acceptance", type: "rate" },
    { key: "linkedin_replied_pct", label: "LinkedIn reply", type: "rate" },
    { key: "emailed", label: "Emailed", type: "count" },
    { key: "hard_bounced_pct", label: "Hard bounce", type: "rate" },
    { key: "email_replied_pct", label: "Email reply", type: "rate" }
  ];

  // the common orders, offered in the card's "Sort by" menu; a column header click can
  // also pick any column in either direction
  var SORTS = [
    ["last_sent_on", -1, "Most recent send"],
    ["updated_on", -1, "Recently updated"],
    ["created_on", -1, "Newest created"],
    ["created_on", 1, "Oldest created"],
    ["started_on", -1, "Newest started"],
    ["started_on", 1, "Oldest started"],
    ["left_to_contact", -1, "Most left to contact"],
    ["sender", 1, "Sender"],
    ["name", 1, "Campaign name"],
    ["status", 1, "Status"],
    ["invited", -1, "Most invited"],
    ["accepted_pct", -1, "Highest acceptance"],
    ["linkedin_replied_pct", -1, "Highest LinkedIn reply"],
    ["emailed", -1, "Most emailed"],
    ["hard_bounced_pct", -1, "Highest hard bounce"],
    ["email_replied_pct", -1, "Highest email reply"]
  ];

  function compareValues(x, y, dir) {
    // an empty value sorts last in either direction
    if (x === null || x === undefined) { return y === null || y === undefined ? 0 : 1; }
    if (y === null || y === undefined) { return -1; }
    if (typeof x === "string") { return dir * x.localeCompare(y); }
    return dir * (x - y);
  }

  function sortedCampaigns(rows) {
    var key = state.sort.key, dir = state.sort.dir;
    // ties (one sender's campaigns, equal counts) fall back to the most recent send, then the newest campaign
    return rows.slice().sort(function (a, b) {
      return compareValues(a[key], b[key], dir) ||
        compareValues(a.last_sent_on, b.last_sent_on, -1) ||
        b.id - a.id;
    });
  }

  function dateCell(iso) {
    var td = el("td", iso ? shortDate(iso) + ", " + localDate(iso).getFullYear() : "–", "num");
    if (iso) { td.title = longDate(iso); }
    return td;
  }

  function rateCell(value, untracked) {
    var td = el("td", null, "num");
    if (untracked) { td.textContent = "–"; td.title = "Not tracked per campaign for this older campaign"; return td; }
    var wrap = el("span", null, "rate");
    wrap.appendChild(el("span", pct(value)));
    var meter = el("span", null, "meter"), fill = el("i");
    fill.style.width = (value === null ? 0 : Math.min(100, value)) + "%";
    meter.appendChild(fill);
    meter.setAttribute("aria-hidden", "true");
    wrap.appendChild(meter);
    td.appendChild(wrap);
    return td;
  }

  function syncSortPicker() {
    var picker = cards.campaignSort, value = state.sort.key + ":" + state.sort.dir;
    var known = SORTS.some(function (s) { return s[0] + ":" + s[1] === value; });
    picker.custom.hidden = known;
    picker.select.value = known ? value : "custom";
  }

  function renderCampaigns(data) {
    var card = cards.campaigns;
    syncSortPicker();
    setCard(card, function (v) {
      if (!data.campaigns.length) {
        v.appendChild(empty(state.filters.left === "all" ? "No campaign has people in this period." : "No campaign matches these filters."));
        return;
      }
      var wrap = el("div", null, "table-wrap"), t = el("table", null, "data"), thead = el("thead"), head = el("tr"), body = el("tbody");
      COLUMNS.forEach(function (col) {
        var th = el("th", null, col.type === "text" ? null : "num");
        var button = el("button", col.label, "sort");
        button.type = "button";
        if (state.sort.key === col.key) {
          th.setAttribute("aria-sort", state.sort.dir > 0 ? "ascending" : "descending");
          button.textContent = col.label + (state.sort.dir > 0 ? " ↑" : " ↓");
        }
        button.addEventListener("click", function () {
          var first = col.type === "text" ? 1 : -1;
          state.sort = { key: col.key, dir: state.sort.key === col.key ? -state.sort.dir : first };
          renderCampaigns(state.data);
        });
        th.appendChild(button);
        head.appendChild(th);
      });
      thead.appendChild(head);
      sortedCampaigns(data.campaigns).forEach(function (c) {
        var tr = el("tr", null, "clickable" + (String(c.id) === state.filters.campaign ? " selected" : ""));
        var nameCell = el("td"), pick = el("button", c.name, "linklike");
        pick.type = "button";
        pick.title = "Show only this campaign";
        pick.addEventListener("click", function (e) { e.stopPropagation(); setFilter("campaign", String(c.id)); });
        nameCell.appendChild(pick);
        tr.appendChild(nameCell);
        tr.appendChild(el("td", c.sender));
        tr.appendChild(el("td", label(STATUS_WORDS, c.status)));
        tr.appendChild(dateCell(c.created_on));
        tr.appendChild(dateCell(c.updated_on));
        tr.appendChild(dateCell(c.started_on));
        tr.appendChild(dateCell(c.last_sent_on));
        var leftCell = el("td", whole.format(c.left_to_contact), "num");
        leftCell.title = whole.format(c.left_to_contact) + " of " + plural(c.people, "person", "people") + " not contacted yet";
        tr.appendChild(leftCell);
        tr.appendChild(el("td", whole.format(c.invited), "num"));
        tr.appendChild(rateCell(c.accepted_pct, false));
        tr.appendChild(rateCell(c.linkedin_replied_pct, false));
        var emailedCell = el("td", c.version_bound ? whole.format(c.emailed) : "–", "num");
        if (!c.version_bound) { emailedCell.title = "Not tracked per campaign for this older campaign"; }
        tr.appendChild(emailedCell);
        tr.appendChild(rateCell(c.hard_bounced_pct, !c.version_bound));
        tr.appendChild(rateCell(c.email_replied_pct, !c.version_bound));
        tr.addEventListener("click", function () { setFilter("campaign", String(c.id)); });
        body.appendChild(tr);
      });
      append(t, [thead, body]);
      wrap.appendChild(t);
      v.appendChild(wrap);
    }, null);
  }

  // ---- bounced addresses -------------------------------------------------------------

  function renderBounced(data) {
    var rows = data.bounced.rows, more = data.bounced.more;
    setCard(cards.bounced, function (v) {
      if (!rows.length) { v.appendChild(empty("No bounced addresses in this period.")); return; }
      var wrap = el("div", null, "table-wrap");
      wrap.appendChild(dataTable(
        ["Address", "Name", "Company", "Kind", "Reason", "Step", "Received", "Match", "Sent after", "Next queued"],
        rows.map(function (r) {
          return [r.recipient, r.name, r.company, label(KINDS, r.kind), reasonText(r),
            r.step === null || r.step === undefined ? "–" : r.step + 1,
            r.received_day,
            r.matched_by ? label(MATCHES, r.matched_by) : "",
            r.emails_after_bounce, r.later_step_queued ? "yes" : "no"];
        }),
        [false, false, false, false, false, true, false, false, true, false]));
      v.appendChild(wrap);
    }, null, more ? "And " + plural(more, "more bounced person", "more bounced people") + " not shown; narrow the filters to see them." : "");
  }

  // ---- page frame ---------------------------------------------------------------------

  function buildBoard() {
    var board = $("board");
    var section = el("section", null, "span-2");
    section.setAttribute("aria-label", "Headline numbers");
    var head = el("div", null, "kpi-head"), caption = el("p", null, "kpi-caption"), kpis = el("div", null, "kpis");
    var toggle = el("button", "Show lines as table", "toggle"), tableBox = el("div", null, "table-wrap kpi-table");
    toggle.type = "button";
    toggle.setAttribute("aria-pressed", "false");
    tableBox.hidden = true;
    var kpiTableState = {
      showing: false, builder: null,
      paint: function () {
        tableBox.hidden = !kpiTableState.showing;
        clear(tableBox);
        if (kpiTableState.showing && kpiTableState.builder) { tableBox.appendChild(kpiTableState.builder()); }
      }
    };
    toggle.addEventListener("click", function () {
      kpiTableState.showing = !kpiTableState.showing;
      toggle.setAttribute("aria-pressed", String(kpiTableState.showing));
      toggle.textContent = kpiTableState.showing ? "Hide table" : "Show lines as table";
      kpiTableState.paint();
    });
    cards.kpis = kpis;
    cards.kpiCaption = caption;
    cards.kpiTable = kpiTableState;
    board.appendChild(append(section, [append(head, [caption, toggle]), kpis, tableBox]));
    var specs = [
      ["linkedin", "LinkedIn funnel", "People invited in this period, followed to acceptance and reply."],
      ["email", "Email funnel", "People who reached the email stage in this period, followed to a reply."],
      ["outreach", "Outreach over time", ""],
      ["responses", "Responses over time", ""],
      ["campaigns", "Campaigns compared", "One row per campaign with people in this period (with People left to contact set, every matching campaign). Created is when its first person was added, Updated its latest change, Started and Last send its first and latest outreach, and Left to contact the people never contacted yet; these are all time. Click a campaign to filter the board to it.", { wide: true, toggle: false }],
      ["breakdown", "Breakdown", "Rates by group, highest first; n is the number of people behind each rate."],
      ["reasons", "Bounce reasons", "Hard-bounced people by the reason the receiving server gave."],
      ["bounced", "Bounced addresses", "One row per bounced person, newest first, up to 200.", { wide: true, toggle: false }]
    ];
    specs.forEach(function (s) { board.appendChild(makeCard(s[0], s[1], s[2], s[3]).root); });

    var dimSelect = el("select"), metricSelect = el("select");
    dimSelect.setAttribute("aria-label", "Break down by");
    metricSelect.setAttribute("aria-label", "Metric");
    Object.keys(DIMENSIONS).forEach(function (k) { dimSelect.appendChild(new Option(DIMENSIONS[k], k)); });
    Object.keys(METRICS).forEach(function (k) { metricSelect.appendChild(new Option(METRICS[k], k)); });
    dimSelect.addEventListener("change", function () { state.breakdown.dim = dimSelect.value; if (state.data) { renderBreakdown(state.data); } });
    metricSelect.addEventListener("change", function () { state.breakdown.metric = metricSelect.value; if (state.data) { renderBreakdown(state.data); } });
    var pickers = el("div", null, "card-pickers");
    append(pickers, [el("span", "By"), dimSelect, el("span", "showing"), metricSelect]);
    cards.breakdown.root.insertBefore(pickers, cards.breakdown.view);

    var sortSelect = el("select");
    sortSelect.setAttribute("aria-label", "Sort campaigns by");
    SORTS.forEach(function (s) { sortSelect.appendChild(new Option(s[2], s[0] + ":" + s[1])); });
    var custom = new Option("Column header order", "custom");
    custom.disabled = true;
    sortSelect.appendChild(custom);
    sortSelect.addEventListener("change", function () {
      var parts = sortSelect.value.split(":");
      state.sort = { key: parts[0], dir: Number(parts[1]) };
      if (state.data) { renderCampaigns(state.data); }
    });
    var sortPickers = el("div", null, "card-pickers");
    append(sortPickers, [el("span", "Sort by"), sortSelect]);
    cards.campaigns.root.insertBefore(sortPickers, cards.campaigns.view);
    cards.campaignSort = { select: sortSelect, custom: custom };

    board.hidden = true;
  }

  function renderScans(mailboxes) {
    var scans = $("scans");
    clear(scans);
    var keys = Object.keys(mailboxes).sort();
    keys.forEach(function (key) {
      var s = mailboxes[key];
      var text = label(MAILBOXES, key) + ": Last refreshed " + when(s.finished_at || s.started_at);
      if (s.error === "capped") { text += " (more notices remain; press Refresh again)"; }
      else if (s.error === "GmailAuthError") { text += " (Gmail access needs to be reconnected)"; }
      else if (s.error) { text += " (last scan failed)"; }
      scans.appendChild(el("div", text));
    });
    if (!keys.length) { scans.appendChild(el("div", "Last refreshed: never")); }
  }

  function renderNotices(data) {
    var box = $("notices");
    clear(box);
    if (data.excluded_unbound) {
      box.appendChild(el("div", "Emails sent, bounces and replies are not tracked per campaign for " +
        plural(data.excluded_unbound, "older campaign", "older campaigns") +
        " in this view. Their people count in the LinkedIn numbers and the address lookup only.", "notice"));
    }
  }

  function status(text) { $("status").textContent = text; }

  function render(data) {
    state.data = data;
    state.hidden = {};
    $("board").hidden = false;
    renderScans(data.mailboxes);
    renderNotices(data);
    renderKpis(data);
    renderFunnels(data);
    renderSeries(data);
    renderCampaigns(data);
    renderBreakdown(data);
    renderReasons(data);
    renderBounced(data);
  }

  function message(text, isError) {
    var box = $("notices");
    clear(box);
    box.appendChild(el("div", text, "notice" + (isError ? " err" : "")));
  }

  function getJson(query) {
    return fetch("?" + query, { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) {
        if (r.status === 401) { window.location.reload(); return new Promise(function () {}); }
        return r.json().then(function (j) { return { status: r.status, body: j }; });
      });
  }

  var FAILED = "The dashboard could not load its data. Try again in a minute.";

  // Until a load succeeds the board stays dimmed, so numbers for other filters never look current.
  function load() {
    var id = ++state.request;
    var board = $("board");
    board.classList.add("is-loading");
    board.setAttribute("aria-busy", "true");
    status("Loading…");
    var params = new URLSearchParams({ view: "board" });
    Object.keys(DEFAULTS).forEach(function (k) { params.set(k, state.filters[k]); });
    function failed(text, isError) {
      if (id !== state.request) { return; }
      message(text, isError);
      status(text);
      board.setAttribute("aria-busy", "false");
    }
    return getJson(params.toString()).then(function (res) {
      if (id !== state.request) { return; }
      if (res.status !== 200) { failed(FAILED, true); return; }
      if (!res.body.setup) {
        failed("The dashboard is not set up yet. The bounce tables have not been created in the database.", false);
        return;
      }
      fillOptions(res.body.filters);
      if (dropStaleFilters(res.body.filters)) { syncControls(); load(); return; }
      render(res.body);
      board.classList.remove("is-loading");
      board.setAttribute("aria-busy", "false");
      status("Updated " + new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
    }).catch(function () { failed(FAILED, true); });
  }

  function describe(r) {
    var name = label(MAILBOXES, r.mailbox) + ": ";
    if (r.status === "ok") { return name + (r.stored ? r.stored + " new bounce notices stored" : "already up to date"); }
    if (r.status === "capped") { return name + r.stored + " stored; more will follow on the next refresh"; }
    if (r.status === "running") { return name + "a scan is already running"; }
    if (r.status === "cooldown") { return name + "refreshed less than two minutes ago"; }
    if (r.status === "not_configured") { return name + "Gmail is not connected for this mailbox"; }
    if (r.error === "GmailAuthError") { return name + "Gmail access needs to be reconnected"; }
    return name + "the scan failed";
  }

  $("refresh").addEventListener("click", function () {
    var button = $("refresh"), out = $("refresh-result");
    button.disabled = true;
    out.textContent = "Refreshing…";
    fetch("?action=refresh", { method: "POST", credentials: "same-origin", headers: { "X-Dashboard": "1", "Accept": "application/json" } })
      .then(function (r) {
        if (r.status === 401) { window.location.reload(); return null; }
        return r.json().then(function (j) { return { status: r.status, body: j }; });
      })
      .then(function (res) {
        if (!res) { return; }
        clear(out);
        if (res.status !== 200) { out.textContent = "The refresh could not run."; return; }
        if (res.body.setup === false) { out.textContent = "The dashboard is not set up yet."; return; }
        res.body.results.forEach(function (r) { out.appendChild(el("div", describe(r))); });
        return load();
      })
      .catch(function () { out.textContent = "The refresh could not run."; })
      .then(function () { button.disabled = false; });
  });

  [["f-range", "range"], ["f-sender", "sender"], ["f-campaign", "campaign"], ["f-status", "status"], ["f-left", "left"], ["f-icp", "icp"]].forEach(function (pair) {
    $(pair[0]).addEventListener("change", function (e) { setFilter(pair[1], e.target.value); });
  });
  window.addEventListener("hashchange", function () { state.filters = readHash(); syncControls(); load(); });
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { if (state.data) { renderKpis(state.data); renderSeries(state.data); } }, 150);
  });

  buildBoard();
  syncControls();
  writeHash();
  load();
})();
