"""The two HTML documents. Data is rendered with textContent only, never as markup."""

SCHEDULE_LABEL = "Press Refresh to check Gmail for new bounces"

_STYLE = """
:root{color-scheme:light dark;--bg:#fafaf9;--fg:#1c1917;--muted:#78716c;--card:#fff;--line:#e7e5e4;--accent:#1d4ed8;--bad:#b91c1c}
@media (prefers-color-scheme:dark){:root{--bg:#111110;--fg:#f5f5f4;--muted:#a8a29e;--card:#1c1b1a;--line:#2e2c2a;--accent:#60a5fa;--bad:#f87171}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:20px 16px 60px}
h1{font-size:20px;margin:0 0 4px}
.muted{color:var(--muted);font-size:13px}
.bar{display:flex;flex-wrap:wrap;gap:10px;align-items:end;margin:16px 0}
label{display:flex;flex-direction:column;font-size:12px;color:var(--muted);gap:3px}
select,input,button{font:inherit;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg)}
button{cursor:pointer;background:var(--accent);color:#fff;border-color:var(--accent)}
button:disabled{opacity:.6;cursor:wait}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
.card h2{font-size:16px;margin:0}
.line{margin:8px 0 0}
.tag{font-size:12px;color:var(--muted)}
.grid{display:flex;flex-wrap:wrap;gap:6px 18px}
.grid span b{font-weight:600}
details{margin-top:8px;border-top:1px solid var(--line);padding-top:6px}
summary{cursor:pointer;font-weight:600}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:6px;display:block;overflow-x:auto}
th,td{text-align:left;padding:4px 10px 4px 0;white-space:nowrap}
th{color:var(--muted);font-weight:500}
.err{color:var(--bad)}
.notice{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
form{display:flex;flex-direction:column;gap:12px;max-width:320px;margin:20vh auto 0}
"""

LOGIN_HTML = (
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Campaign dashboard</title>
<style>"""
    + _STYLE
    + """</style></head><body><main>
<form method="post" action="?action=login">
<h1>Campaign dashboard</h1>
<!--msg-->
<label>Password<input type="password" name="password" autocomplete="current-password" required autofocus></label>
<button type="submit">Sign in</button>
</form></main></body></html>"""
)

LOGIN_FAILED_HTML = LOGIN_HTML.replace("<!--msg-->", '<p class="err">That password is not right.</p>')

APP_HTML = (
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Campaign dashboard</title>
<style>"""
    + _STYLE
    + """</style></head><body><main>
<h1>Campaign dashboard</h1>
<div class="muted" id="schedule"></div>
<div class="bar">
<label>Sender<select id="sender"><option value="all">All</option><option>Arian</option><option>Eddy</option><option>Athena</option><option>Leili</option></select></label>
<label>Status<select id="status"><option value="all">All</option><option value="active">Active</option><option value="disabled">Disabled</option><option value="finished">Finished</option></select></label>
<label>Date range<select id="days"><option value="30">Last 30 days</option><option value="90" selected>Last 90 days</option><option value="365">Last year</option><option value="all">All time</option></select></label>
<button id="refresh" type="button">Refresh</button>
</div>
<div id="scans" class="muted"></div>
<div id="refresh-result" class="muted"></div>
<div id="message"></div>
<div id="campaigns"></div>
</main>
<script>
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };

  function el(tag, text, cls) {
    var node = document.createElement(tag);
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    if (cls) { node.className = cls; }
    return node;
  }
  function pct(value) { return value === null || value === undefined ? "\\u2013" : value + "%"; }
  function num(value) { return value === null || value === undefined ? "\\u2013" : String(value); }
  function stat(label, value) {
    var s = el("span");
    s.appendChild(document.createTextNode(label + " "));
    s.appendChild(el("b", value));
    return s;
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  var REASONS = {
    no_such_mailbox: "No such mailbox", policy_block: "Blocked by the recipient's server",
    mail_loop: "Mail loop at the recipient's server", mailbox_full: "Mailbox full",
    unreachable: "Server unreachable", other: "Other"
  };
  var KINDS = { hard: "Bounced", soft: "Delayed" };
  var MATCHES = { message_id: "exact email", thread: "same thread", recipient: "matched by address only" };
  var CHANNELS = { gmail: "Email", linkedin_connect: "LinkedIn invite", linkedin_followup: "LinkedIn follow-up" };
  var MAILBOXES = { arian_boundera: "Arian's mailbox", eddy_boundera: "Eddy's mailbox" };
  function label(map, value) {
    return Object.prototype.hasOwnProperty.call(map, value) ? map[value] : value;
  }
  function reasonText(r) {
    var base = r.reason ? label(REASONS, r.reason) : "";
    if (r.status_code) { return base ? base + " (" + r.status_code + ")" : String(r.status_code); }
    return base;
  }
  function dash(value) { return value === undefined || value === null ? "\\u2013" : value; }

  function getJson(query) {
    return fetch("?" + query, { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) {
        if (r.status === 401) { window.location.reload(); return new Promise(function () {}); }
        return r.json().then(function (j) { return { status: r.status, body: j }; });
      });
  }

  function table(headers, rows) {
    var t = el("table"), head = el("tr");
    headers.forEach(function (h) { head.appendChild(el("th", h)); });
    t.appendChild(head);
    rows.forEach(function (row) {
      var tr = el("tr");
      row.forEach(function (cell) { tr.appendChild(el("td", cell)); });
      t.appendChild(tr);
    });
    return t;
  }

  function empty(box) { box.appendChild(el("div", "Nothing to show yet.", "muted")); }

  function detailSections(c) {
    var cache = null;
    function fetchDetail() {
      if (!cache) {
        cache = getJson("view=campaign&id=" + encodeURIComponent(c.id)).then(function (res) {
          if (res.status !== 200) { cache = null; }
          return res;
        }).catch(function (err) { cache = null; throw err; });
      }
      return cache;
    }
    function section(title, build) {
      var d = el("details"), loaded = false, box = el("div");
      d.appendChild(el("summary", title));
      d.appendChild(box);
      d.addEventListener("toggle", function () {
        if (!d.open || loaded) { return; }
        loaded = true;
        box.textContent = "Loading\\u2026";
        fetchDetail().then(function (res) {
          clear(box);
          if (res.status !== 200) { box.textContent = "Could not load this campaign."; loaded = false; return; }
          build(box, res.body);
        }).catch(function () {
          loaded = false;
          box.textContent = "Could not load this section. Open it again to retry.";
        });
      });
      return d;
    }
    return [
      section("By ICP", function (box, d) {
        if (!d.by_icp.length) { return empty(box); }
        box.appendChild(table(["ICP", "People", "Invited", "Accepted", "Emailed", "Hard bounced", "Email replied"],
          d.by_icp.map(function (r) { return [r.audience, r.people, r.invited, r.accepted, r.emailed, r.hard_bounced, r.email_replied]; })));
      }),
      section("By step", function (box, d) {
        if (!d.by_step.length) { return empty(box); }
        box.appendChild(table(["Channel", "Step", "Sent", "Failed", "Unclear", "Hard bounced"],
          d.by_step.map(function (r) { return [label(CHANNELS, r.channel), r.step + 1, r.sent, r.failed, r.unclear, dash(r.hard_bounced)]; })));
      }),
      section("By copy variant", function (box, d) {
        if (!d.by_variant.length) { return empty(box); }
        box.appendChild(table(["Channel", "Step", "Variant", "Sent", "Accepted", "Hard bounced"],
          d.by_variant.map(function (r) { return [label(CHANNELS, r.channel), r.step + 1, r.variant, r.sent, dash(r.accepted), dash(r.hard_bounced)]; })));
      }),
      section(c.email.tracked ? "Bounced addresses (" + ((c.email.hard_bounced || 0) + (c.email.delayed || 0)) + ")" : "Bounced addresses", function (box, d) {
        if (!d.bounced.length) { return empty(box); }
        box.appendChild(table(["Address", "Name", "Company", "Kind", "Reason", "Step", "Received", "Match", "Sent after", "Next queued"],
          d.bounced.map(function (r) {
            return [r.recipient, r.name, r.company, label(KINDS, r.kind), reasonText(r),
              r.step === null || r.step === undefined ? "\\u2013" : r.step + 1,
              String(r.received_at).slice(0, 10),
              r.matched_by ? label(MATCHES, r.matched_by) : "",
              r.emails_after_bounce, r.later_step_queued ? "yes" : "no"];
          })));
      })
    ];
  }

  function campaignBlock(c) {
    var card = el("div", null, "card");
    card.appendChild(el("h2", c.name));
    card.appendChild(el("div", (c.sender || "") + " \\u00b7 " + c.status, "tag"));

    var li = el("div", null, "line grid");
    li.appendChild(el("b", "LinkedIn"));
    li.appendChild(stat("Invited", num(c.linkedin.invited)));
    li.appendChild(stat("Accepted", num(c.linkedin.accepted) + " (" + pct(c.linkedin.accepted_pct) + ")"));
    li.appendChild(stat("Replied", num(c.linkedin.replied) + " (" + pct(c.linkedin.replied_pct) + ")"));
    c.linkedin.followups.forEach(function (f) {
      li.appendChild(stat("Follow-up " + (f.step + 1) + " sent", num(f.sent)));
    });
    card.appendChild(li);

    var e = c.email, em = el("div", null, "line grid");
    em.appendChild(el("b", "Email"));
    em.appendChild(stat("Reached", num(e.reached)));
    em.appendChild(stat("Address found (inferred)", num(e.found) + " (" + pct(e.found_pct) + ")"));
    em.appendChild(stat("Not found", num(e.not_found) + " (" + pct(e.not_found_pct) + ")"));
    em.appendChild(stat("No answer", num(e.no_answer) + " (" + pct(e.no_answer_pct) + ")"));
    if (e.held) { em.appendChild(stat("Held", num(e.held))); }
    card.appendChild(em);
    if (e.tracked) {
      var sent = el("div", null, "line grid");
      sent.appendChild(stat("Emailed", num(e.emailed)));
      sent.appendChild(stat("Hard bounced", num(e.hard_bounced) + " (" + pct(e.hard_bounced_pct) + ")"));
      sent.appendChild(stat("Delayed", num(e.delayed)));
      sent.appendChild(stat("Replied", num(e.replied) + " (" + pct(e.replied_pct) + ")"));
      card.appendChild(sent);
    } else {
      card.appendChild(el("div", "Emails sent, bounces and replies are not tracked per campaign for this older campaign.", "line muted"));
    }
    detailSections(c).forEach(function (s) { card.appendChild(s); });
    return card;
  }

  function when(iso) {
    if (!iso) { return "never"; }
    var d = new Date(iso);
    return isNaN(d.getTime()) ? "unknown" : d.toLocaleString();
  }

  function render(data) {
    var message = $("message"), box = $("campaigns"), scans = $("scans");
    clear(message); clear(box); clear(scans);
    if (!data.setup) {
      message.appendChild(el("div", "The dashboard is not set up yet. The bounce tables have not been created in the database.", "notice"));
      return;
    }
    $("schedule").textContent = data.schedule;
    var keys = Object.keys(data.mailboxes).sort();
    keys.forEach(function (key) {
      var s = data.mailboxes[key];
      var text = label(MAILBOXES, key) + ": Last refreshed " + when(s.finished_at || s.started_at);
      if (s.error === "capped") { text += " (more notices remain; press Refresh again)"; }
      else if (s.error === "GmailAuthError") { text += " (Gmail access needs to be reconnected)"; }
      else if (s.error) { text += " (last scan failed)"; }
      scans.appendChild(el("div", text));
    });
    if (!keys.length) { scans.appendChild(el("div", "Last refreshed: never")); }
    if (!data.campaigns.length) {
      message.appendChild(el("div", "No campaigns match these filters.", "notice"));
    }
    data.campaigns.forEach(function (c) { box.appendChild(campaignBlock(c)); });
  }

  function load() {
    var q = "view=data&sender=" + encodeURIComponent($("sender").value) +
      "&status=" + encodeURIComponent($("status").value) +
      "&days=" + encodeURIComponent($("days").value);
    return getJson(q).then(function (res) {
      if (res.status !== 200) {
        clear($("message"));
        $("message").appendChild(el("div", "The dashboard could not load its data. Try again in a minute.", "notice err"));
        return;
      }
      render(res.body);
    }).catch(function () {
      clear($("message"));
      $("message").appendChild(el("div", "The dashboard could not load its data. Try again in a minute.", "notice err"));
    });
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
    out.textContent = "Refreshing\\u2026";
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

  ["sender", "status", "days"].forEach(function (id) { $(id).addEventListener("change", load); });
  load();
})();
</script></body></html>"""
)
