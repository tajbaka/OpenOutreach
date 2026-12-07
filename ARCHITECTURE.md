# Architecture

**CRM publisher locking** uses `linkedin/crm_lock.py` and one dedicated database
session. Before lock SQL, typed connection timeouts get at most three connection
attempts with 5/15-second waits and a 10-second connection-timeout cap (shorter
configured values are preserved). Failed connection attempts are closed; warnings
contain only retry counts and delays. Authentication and other errors propagate.
The retry scope excludes lock acquisition SQL, contention, the protected body
and release; none can be replayed to recover ownership or declare completion.

**Contextual CRM native readback** uses the pure `crm/review_readback.py` helper.
It compares complete expected and observed native snapshots, excluding only
CellData's derived display fields. Explicit value edits allow an omitted literal
empty string and reviewed literal URL link replacement/removal; all other
values, formulas, links, notes, validation, formatting, IDs and dimensions must
match. It performs no I/O and grants no completion status. The contextual runner
still owns source coverage, stable-identity planning, locking, item conservation
and completion checks. See `docs/review-completion-policy.md`.

**Scheduled contextual CRM receipts** use `crm/review_receipt.py` to keep source
checkpoints in progress and finalize current completion with the monitor's
aggregate advisory hold count. The receipt builder requires current discovery,
source review, independent work and locked six-tab readback results, with zero
pending actions, uncertain writes and blocking failures. Historical completion
and its watermark are tracked separately. See `docs/review-completion-policy.md`.

**Contextual CRM reviews** use `gmail/review_history.py` for unresolved Gmail `messagesAdded` references after fresh paginated discovery, including Sent. The helper uses the verified mailbox and exact provider IDs, deduplicates references, and counts History-only additions whose message and thread both return 404 and are absent from current discovery and linked evidence. The contextual runner uses recovered messages and records aggregate skip reasons. Mailbox errors, required evidence and conflicting identities retain their existing hold rules. See `docs/actions-workflow.md`.

**Contextual Gmail thread retrieval** uses the read-only `gmail/review_threads.py` iterator. It verifies the mailbox, deduplicates exact thread IDs, starts at most 40 full reads per minute, and retries explicit quota responses on the same thread with bounded backoff. The runner saves successful reads incrementally and checks required IDs against the private same-run results before completing coverage. The History skip criteria and the full-review verification gate still apply.

**Cal.com settings skill (2026-11-17):** `skills/openoutreach-calcom/` supplies an API-v2 workflow and standalone `scripts/calcom_api.py` for reading and explicitly requested edits to availability schedules, event types and profile preferences. It reads optional `CALCOM_API_KEY` / `CALCOM_EXPECTED_USER_ID` from the ignored repo `.env`, pins per-resource API versions, restricts requests to Cal.com's HTTPS API with redirects disabled, previews PATCH by default, checks owner identity before PATCH and independently reads back the resource. It has no Django/database/worker dependency and does not run automatically. Credential readiness is established by live `/me` verification.

**Google Drive repo-auth skill (2026-11-10):** `skills/openoutreach-google-drive/` routes OpenOutreach Drive discovery, reads, downloads and authorized file operations through the repo's configured Google authentication and API. The existing `GoogleDriveSource` uses `GOOGLE_SHEETS_CREDENTIALS_PATH` with `drive.readonly`; account-specific writes require the appropriate repo-managed Drive OAuth access. Missing access is reported rather than falling back to Codex-connected Drive accounts. AGENTS.md and the Sheets discovery route reference this skill, with a personal skill-folder link for automatic discovery on this Mac. The skill contains no credentials and does not change runtime auth, scopes, campaigns or sends.

**Repost browser repairs (2026-10-29):** `linkedin/actions/repost.py` resolves its exact owned target through `_page_target_id`, skipping closed page entries and Chromium's `Target.attachToTarget` missing-target race after a prior owned tab closes. Unexpected CDP failures still propagate and cleanup closes only the created target. Repost/Post ancestor checks map their Playwright text selectors to native button CSS before calling DOM `closest()`. Observed SDUI button-role menu labels and the native open `dialog` containing `com.linkedin.sdui.flagshipnav.sharing.ShareCompose` are supported. Its final `Repost` control requires both that composer and the HTTPS `/sharing/compose` route; messaging overlays are excluded from editor discovery. This preserves label/uniqueness, menu-trigger, exact-commentary and submission-ledger checks. The isolated daemon-browser suite includes repost action, ledger and supervisor regressions, including a stale page preceding an unrelated tab and the owned target. Plain reposts, other operators and activity-based fallback verification are unverified live.

**Contextual Actions layout and ordering (2026-11-30 and 2026-12-01):** The Actions tab shows one row per verified company/account; items for several people at one company are numbered in that row and name the person, and a contact without a verified company keeps its own row. Hidden `action_items` keeps each item's UUID, contact identity, evidence, timing, links and notes; absorbed rows are archived as merged and the canonical row UUID stays stable. Rows sort by relationship group (buyer or one degree from a specific buyer, then potential partner, then unqualified), then buyer stage closest to close, then judgment of urgency, value, engagement and actionability; Status and Next review carry urgency without moving rows, and hidden `priority` records the group, stage used and basis. Priority (High/Medium/Low), Status and Context are each automatic unless the user overwrites them: hidden Evidence `display_baseline` holds what the review last wrote, a differing value is kept as the user's, and `Auto` or blank hands it back. Priority is the first sort key (automatic tier: High for buyers at Evaluation or later, Medium for other buyers, Low for partners and unqualified), with the ranking order inside each tier. A user Status of `Done`, `Done <n>` or `Not relevant` archives and removes those items without recreating them; `In progress` holds them. A user-written Context is operator notes. The separate `My status` and Notes columns were removed on 2026-12-01. Website resource-request form submissions are out of scope; demo requests are in. Vendor relationships (the other side selling to Boundera) are excluded from evidence of who is selling to whom, without a stored vendor list. Columns are located by header on every run because the user rearranges and hides them; hidden columns are still maintained and their hidden state is never changed by the review. A user value is not source evidence and changes no CRM or Active Accounts data. See `docs/actions-workflow.md`.

**Active Accounts stage sorting (2026-10-29):** The contextual Next step review now stably sorts complete native Active Accounts rows by their existing Stage after every run, including runs with no Next step changes. `docs/active-account-next-steps-workflow.md` defines the live dropdown order, stable ties, identity-based protected-cell/row-height readback and final publisher-lock/human-edit checks. Stage values remain manual; Next step is still the only writable cell-value column. This is the sole exception to older preserve-row-order guidance for this Codex review. The Windows publishers and CRM database are unchanged.

**Queued LinkedIn reposts (2026-10-29):** `linkedin/reposts.py` owns the `LinkedInRepost` ledger (migrations 0035-0036; never a `Task`, so running daemons cannot claim or fail it), strict enqueue validation, and one worker run. Social Studio's dashboard writes queued rows with `scheduled_for` directly into this table. Whenever the LinkedIn daemon is on (no separate setting since 2026-11-02), `daemon_supervisor.py` checks every 120 seconds (bounded DB read) and starts `run_linkedin_repost_once` only when no repost child is running and this sender has a due queued row; it enforces a 1,020-second backstop and stops the child as a separate step before restarts, on daemon exit and at shutdown. The child resolves its exact sender, marks interrupted rows `uncertain`, attaches to the daemon browser over loopback CDP (the daemon always opens the port), claims one row, and `linkedin/actions/repost.py` opens its own targets, records `click_attempted_at` before the single final click and accepts only a verified new permalink as `sent`. See `docs/linkedin-reposts.md`.

**Queued personal LinkedIn posts (2026-11-02):** `linkedin/personal_posts.py` owns the `LinkedInPost` ledger (migration 0042; never a `Task`) and one worker run; `linkedin/actions/personal_post.py` publishes text, an image or a document from the member's own profile over the daemon's CDP browser. Social Studio's dashboard writes queued rows directly. Whenever the LinkedIn daemon is on (no separate setting), `daemon_supervisor.py` starts the `run_linkedin_post_once` child for a due row, never beside a repost child. See docs/linkedin-posts.md.

**Bounded feed sampling (2026-10-27):** Automatic collection now runs one fresh sample every randomly chosen 55–65 minutes during existing working hours. Each sample lasts a random 165–195 seconds, with 3–6 second reading pauses and smooth 80–100% viewport scrolls; time replaces post/scroll count caps; menu lookup, automatic recovery and daily backlog draining are excluded. Card-local SDUI reaction bindings recover missing IDs without clicking and outrank header anchors; same-namespace ID conflicts are held as ambiguous, and only a card's own timestamp permalink counts as a link identity (quoted/embedded post links are reported, never used). Captionless duplicate keys include the exact post identity, and text-hash matches never move a saved row to another identity. Social-context lines for every reaction type are excluded from authors. These extraction rules also apply to explicit legacy collection. Receipts expose visible/extracted/saved counts, distinguish recommendation modules and retain captionless posts. The per-sender local schedule persists next-due time and holds after failures/interruption; a reservation left by a stopped supervisor becomes a hold and raises into the supervisor's existing scheduling alert. Each sample's 165–195 seconds count from its reservation, so startup cannot push a normal run past the supervisor's 205-second limit. The reaction-binding walk stops at either React copy of the card's fiber and treats a binding that changed between renders as a conflict. Legacy saved-post/daily-job history remains intact. See `docs/linkedin-feed-sampling.md` for implementation and full-supervisor rollout requirements; older daily-collector descriptions below apply only to the explicit legacy command. Live worker rollout remains a separate verification step.

**Confirmed LinkedIn rate limiting:** The browser recovery guard treats Chrome's exact `HTTP ERROR 429` error code, or an HTTP 429 response during feed recovery, as a rate-limit hold. Detection before claiming, after a failed task navigation, or during recovery uses the existing process-local latch and emits one explicit alert. It performs no further recovery navigation or automatic connect reseeding. Generic `ERR_HTTP_RESPONSE_CODE_FAILURE` is not sufficient evidence of 429; unrelated errors retain their existing handling. This narrowly changes the browser guard, not invitation selectors, shared navigation helpers, configured limits, Gmail, or campaign state. The hold does not claim a known reset time or automatically restart the worker.

**Daemon offline-browser recovery (2026-10-26):** `linkedin/browser/recovery.py` gates `run_daemon` before every Task claim. A bounded DOM check detects offline state and Chrome error documents even when `page.url` retains a LinkedIn URL. Recovery uses only the daemon's existing working page, with 15/30/60-second backoff and a 30-second timeout per feed navigation. A successful HTTP response, non-error document, and HTTPS LinkedIn feed URL are required; authentication redirects cannot release the queue. Three failed attempts latch a process-local pause and one degraded alert rather than exit into the supervisor's restart loop. The process continues short waits, leaving independent Gmail, enrichment, listener lifecycle, and supervisor stop/restart controls available. Only a completed browser task replenishes the attempt budget. A recognized network error during a read-only connection sweep arms recovery; the failed Task is not replayed. The same error during a potentially mutating task latches a review hold and suppresses connect reseeding because submission may be uncertain. Operators must reconcile delivery evidence before explicitly restarting a held worker; no automatic send retry or historical Task repair is introduced. Unrelated exceptions retain their existing behavior; unexpected errors in recovery propagate. Regression coverage runs in the isolated campaign QA suite, including pre-claim queue preservation, retry exhaustion, authentication redirects, and no replay after possible submission.

**Contextual CRM workflows (2026-10-23):** The user replaced the generated Actions tab with the former Followups tab, retaining its native sheet identity and hidden Followup UUIDs. `docs/actions-workflow.md` is the Codex review of dated LinkedIn, live Arian Gmail and full Granola meeting context across all business contacts. Actions includes unresolved obligations, evidence-backed follow-ups on engaged relationships and specific verification tasks, inside and outside Active Accounts; requested materials already delivered can have a separate suggested feedback date. Its concise Action type/Next action/Next review/Last touch columns distinguish actual promises from suggestions. Rows follow the fixed ordering described below; unknown value is not zero, planned dates are preserved and rank is explained in hidden Evidence and a managed Context note. Ordinary cold outbound, completed declines and undated nurture are excluded; review dates do not roll forward without new context. Closed Won and Closed Lost accounts are excluded from every Actions type based on recorded stages or clear dated conversation evidence, including accounts outside the manual ledger; archive excluded rows without claiming fulfillment or changing CRM/Active Accounts stages. `docs/active-account-next-steps-workflow.md` is a separate Codex review authorized to update only the manual Active Accounts `Next step` column, including unbound rows; all other columns/rows remain operator-owned. `docs/contextual-crm-review-prompts.md` contains portable run/scheduling instructions. `docs/claude-crm-review.md` adds an optional Claude Code runner for the same two reviews (`scripts/run_claude_crm_review.{ps1,sh}`, preview by default; apply refuses while the Codex automation is ACTIVE and only one runner may be enabled). This supersedes older generated-Actions and absolute no-Active-Accounts-write guidance only for that narrow column. The Windows wrapper now runs context, People and LinkedIn Pending; its health check covers those three phases. Never run `refresh_crm_v2` or `generate_followups` for these reviews, and never bypass the contextual-schema guard. Database Action history is preserved. Daily 09:00 Toronto scheduling runs on one designated computer only.

**PostHog research skill (2026-10-19):** `skills/posthog-analytics/SKILL.md` defines the API-first, read-only research route for Boundera website analytics and booking attribution. The skill reads `POSTHOG_PERSONAL_KEY` from OpenOutreach's ignored `.env` first, with the original sibling Boundera-website `.env.local` only as a missing-value fallback, and verifies US PostHog project 404775. No credential is stored in tracked documentation. Queries use bounded timestamps, result limits and selected properties; exact Cal.com booking IDs connect anonymous website sessions to confirmed bookings. Referrers/UTMs establish observed attribution, not proof of original discovery. `AGENTS.md` routes matching requests to this skill. No application integration, dependency, campaign or scheduling change.

**Connect-path audience resolution:** The connect path resolves mutable `Lead.icp` before `ensure_message_enrollment`, even for an already-frozen Deal. Leads enrolled in a version-bound campaign therefore need `Lead.icp` set to that campaign's audience key; a blank value can be stamped as generic `CSPs`, which the frozen message version cannot resolve.

**Google Sheets API workflow skill (2026-10-13):** `skills/openoutreach-google-sheets/` routes natural-language Sheet requests through OpenOutreach's existing Google authentication and `linkedin/notifications/sheets.py` API helpers. AGENTS.md makes this the default for repo-connected Sheets, with the existing Sales Motion and General ICP Messages skills retaining their specialized rules. Routine verification uses API value/formula readback and native validation/formatting metadata; browser opening or editing requires an explicit user UI request, including when generic plugin guidance asks for visual QA. Manual Active Accounts edits remain distinct from publishers and database writes. The personal skill-folder link provides automatic discovery on this machine; no credentials are included in the skill, and runtime, schema, scheduler and campaign behavior are unchanged.

**CRM identity quarantine (2026-10-11):** `linkedin/crm_v2_quarantine.py` tracks run-local account/action reconciliation issues plus related contacts, Accounts and Opportunities. The refresh orchestrator rolls back the entire provisional database pass on new issues and retries safe evidence only (bounded to ten passes). Active Accounts stays read-only; quarantined human imports, generated Actions and durable baselines are untouched. Existing quarantined Actions rows are carried through the staged copy and verified before the normal atomic swap. Replace-sheet-state remains blocked when identities are quarantined. A private JSON review file (override with `--identity-review-file`) records exact issues and protected IDs; stdout remains aggregate-only. The file is required before Sheet publication. Skips are retried on the next scheduled run, never permanently suppressed. Independent People/LinkedIn Pending projections retain their own exact-match rules. The daily health monitor reports a warning for completed runs with identity skips.

**Stored-only Gemini context (2026-10-02):** The shared `sync_crm_v2_context` command used by hourly ingestion and the midnight CRM pipeline passes `skip_notes=True` to Gmail sync, including its initial pass. Gmail conversation discovery/relink and Granola ingestion are unchanged. Stored Gemini Meeting/MeetingNote data remains available to CRM and scan freshness is not advanced. No schema/data deletion or scheduler changes are required; standalone manual `sync_gmail_context` note imports remain supported.

**Windows CRM health timing (2026-10-02):** `notify_sync_sheets_health` accepts `--expected-run-hour` (0-23, Toronto local time; default 9). This machine's midnight pipeline uses hour 0 and a 03:00 daily health task, posting to the regular `SLACK_WEBHOOK_URL`. The monitor checks scheduler freshness/results and completion of all four pipeline phases. Scheduling does not prove a successful live pipeline run.

**CRM staged readback (2026-09-18):** Only declared human-owned columns use the existing merge semantic normalizer during verification, so unchanged accepted values such as blank unchecked checkboxes and `FALSE` agree. Baseline JSON, stable identities, system cells and row coverage remain exact; actual human-value changes still reject publication. This complements native sheet-end appends without weakening the atomic cutover gates.

**Gmail worker diagnostics (2026-09-18):** `gmail/worker_logging.py` provides a dedicated account-filtered rotating file sink during `run_gmail_worker`. Lifecycle and task events include PID, account, stage and task identity; fatal queue/startup/recovery errors retain exception chains and stack locations while excluding raw messages, source lines, locals and message/token payloads. Known failure reasons use fixed labels. The command re-raises crashes, closes its log handler, and retains instance-guard cleanup. Supervisor restart alerts include the local log path. Rotation is 5 MB with three backups per mailbox. Logging starts when the management command runs, so Django/import failures before that point and forced process termination may leave no fatal record. Sending, retry and account-routing policies are unchanged.

**Completed login race (2026-09-18):** The persistent login path checks the exact HTTPS LinkedIn feed before clicking submit and after a Playwright click timeout. A completed manual login can therefore survive a stale Sign in locator. It retains the ten-minute feed verification wait, using DOM readiness, and propagates unresolved login timeouts and unexpected browser errors. No session storage, account scope, or outbound behavior changes.

**Campaign channel settings (2026-11-16):** Campaigns have optional `enable_linkedin` and `enable_gmail` booleans, both default true (migration 0044). LinkedIn campaign connections and follow-ups and Gmail scheduling, enrichment, and sends check the appropriate field. The retired `ENABLE_GMAIL_SEQUENCE` environment variable has no effect. `start_email_campaign` previews or explicitly queues the first frozen Gmail step for an active, version-bound Gmail-only campaign. Successors use confirmed send times. See `docs/gmail-sequence-plan.md`.

**Sender runtime:** `ENABLE_LINKEDIN_DAEMON` defaults to true. When false, the supervisor runs sender-scoped `run_email_enrichment` alongside the mapped Gmail worker, with no LinkedIn browser, listener, acceptance sweep, manual LinkedIn replies, feed sampling, posts, or reposts. This selection applies at startup and on child restarts under the existing emergency-stop gate. Direct argument-free `manage.py` exits before daemon startup when disabled. Restart the full supervisor to load the flag.

**Personalized collateral skill (2026-09-21):** `skills/boundera-personalized-collateral/` packages the earlier three-company prototype into an agent-guided research skill plus an offline renderer. `docs/outbound-collateral/` retains the three hash-pinned source PDFs. Company-local JSON briefs supply exact current Marketplace offering/stage/class, official logo, sourced background paragraphs and explicit limitations. The helper holds unsupported/conflicting inputs, fills only the mapped fields, validates text fit and pixels outside editable regions, independently renders both pages with Poppler, and exclusively publishes PDF/previews/manifests without overwriting a prior revision. It has no Django, network or sending integration. Optional PyMuPDF/Pillow dependencies live in `requirements/collateral.txt`, separate from worker requirements. Generated PDFs and future videos share ignored `custom_media/<Company Name>/`, with assets, research, previews and scratch files beneath it; shared batch work/dependencies remain in `custom_media/.generation/`. The canonical reusable skill stays outside the ignored tree. Personalization QA is not approval of inherited general claims or authority to send. No campaign, CRM, runtime dependency or source-template changes were made.

**Personalized-invite quota handling (2026-09-17):** `actions/connect.py` recognizes LinkedIn's visible `out of free custom notes` message in invite dialogs and the `interop-outlet` shadow host before/after Add-a-note. It reports the actual restriction and raises the existing `ReachedConnectionLimit`; the task handler marks the sender's connect lane exhausted for today and schedules the next active start without incrementing missing-control attempts or disqualifying the lead. Existing versioned-delivery failure handling preserves frozen copy. No note-free fallback is allowed, and the existing in-process cooldown is not proof of LinkedIn's quota reset or a persistent account stop.

**Optional private reply guidance (2026-09-17):** The manual LinkedIn reply modal adds an optional, stable-ID, 500-character AI instructions input. The signed private draft parser snapshots this field, includes it in new request hashes, and carries it in Check/Retry action values so recovery reuses the same guidance and saved result. Editing or clearing guidance on Retry creates a new instruction-specific request instead. It is transient modal/job input, not Lead metadata, campaign copy, a new DB column, or part of manual-send submission. The private prompt separates operator guidance from untrusted conversation/profile/template data and reads the pure canonical calendar module's five Arian URLs plus event names, durations and purposes, verified in Arc on September 17. Arian gets his catalog by default; other senders only when the instruction explicitly names Arian. Explicit unsupported numeric booking durations stop before the model and preserve the existing reply with a visible correction prompt. There is no 15-minute event; available durations are 20, 30 and 60 minutes. The model must not invent or rewrite links/durations or claim slot availability. Draft success still replaces the reply editor directly; Queue reply is still the only send-enqueue path. No Cal.com writes, new migrations, public-comment/summary changes or campaign changes are included.

**Gmail OAuth workflow skills (2026-09-22):** `skills/gmail-oauth/` is the default router for natural-language email reading, drafting, reply, and send requests, including contextual “send it” follow-ups. A personal skill-folder link can make it available for implicit invocation; AGENTS.md also routes repo email work explicitly. `skills/gmail-read/` remains the read-only search/thread/attachment reference. Both reuse the existing `gmail.client.GmailClient` OAuth lifecycle, `gmail/auth.py` mappings, ignored token paths, and repo `.venv/bin/python`. Chat copy, saved Gmail drafts, and explicitly approved one-off sends are separate authorization levels. One-off replies use Gmail's drafts API with exact sender/recipient/thread and content readback, one submission, Sent verification, and read-only recovery of unclear outcomes. The campaign-worker `GmailClient.send_message()` Task/permit boundary is unchanged and is never used or altered for manual replies. No CRM sync, campaign mutation, new login, browser fallback, runtime or schema change is introduced by this instruction-only skill.

**Private Slack draft background execution (2026-09-17):** `api/slack_reply_drafts.py` owns only private reply drafting/recovery. The existing signed `/api/slack_enrich` router registers a coroutine with the public Vercel SDK and immediately ACKs; the streaming runtime drains that registered work after the response. No unmanaged thread, new daemon or outbound Task is introduced. Function-scoped requirements live in `requirements/slack.txt`; `api/requirements.txt` is a flat, test-checked deployment mirror without altering sender environments. The Vercel builder rejected a parent-relative requirements include. The function duration is 120 seconds; draft jobs are bounded to 90 seconds, model generation to 55 seconds / two 25-second attempts, and individual Slack/DB operations are bounded. Migration 0034 creates `SlackReplyDraftJob` receipts scoped to exact Lead, sender, thread and modal view. A unique revision-derived key and row-locked expiring lease prevent duplicate generation; token-conditional completion rejects replaced workers. Only explicit Check/Retry may reclaim an expired/failed lease. Generated copy is committed before the Slack update and reused on recovery; existing scoped artifacts are updated only when not newer than the job. This is a best-effort runtime-held job with manual recovery, not a durable auto-retry queue. A platform termination before result persistence may require regeneration after lease expiry.

Private draft modal updates are hash-conditional. Loading and failures preserve existing editor IDs/values. Per the user's September 17 request, successful Draft reply completion replaces the input directly using a new block ID and the same body action ID; there is no separate suggestion box or Use draft button. The draft action authorizes replacement when ready, including overwriting typing done while generation is pending. Queue reply remains the sole explicit send-enqueue action. Stale/closed views are never reopened and updates never omit the expected hash. Model retries do not retry actual sends. General summaries, public comment drafting, campaign scheduling and all sender workers retain their original paths. `scripts/qa_campaigns.py --suite slack-drafts` runs this lane and existing Slack regressions against a disposable PostgreSQL cluster; SDK collector tests additionally require the deployment SDK/runtime installed. Offline checks alone do not prove live health.

Slack Lead context displays `Lead.role_tag` as Role, with `Not assigned` for blank tags. The modal omits the Campaign/deal context and Recent LinkedIn messages sections; their underlying data remains available to AI context generation, and the separate reply-modal transcript is unchanged. This is display-only and requires no migration. The Reply on LinkedIn modal also shows this Lead context profile (plus any saved AI summary) at its top, above the thread transcript; the Lead context button and modal are unchanged.

**Slack reply-draft ICP references (2026-09-16):** `fetch_reply_draft_context` wraps the existing context loader only for the two private reply-draft actions. Its raw-SQL `fetch_reply_icp_messaging` matches the exact Lead/canonical sender, rejects conflicting thread owners, and uses exact thread enrollment evidence when available or a unique enrollment with confirmed LinkedIn sends otherwise. Ambiguous/missing/unsupported matches omit examples rather than infer a cohort. It reads only that enrollment's frozen message version, filters the exact audience and effective sender overrides, and passes the approved LinkedIn/email examples plus reviewed Role Tag into the reply prompt. The frozen audience replaces mutable Lead ICP only in this transient payload; other campaigns' Deal context is excluded. No Sheet/JSON import, Django dependency in the serverless path, delivery creation, lead mutation or new schema is added. Conversation content takes precedence, templates are explicitly references rather than sent-message history or regulatory proof, and generated text remains draft-only until manual submission. The general summary/context modal and public-comment lane retain their existing paths. Regression checks cover isolation, fallback, sender overrides, prompt contents and no enqueue.

**Slack reply-draft cohort playbooks (2026-10-29):** `reply_draft_prompt` now centers drafts on three customer cohorts distilled from the approved shared campaign copy: Rev5 providers meeting CR26 VDR/VER (`Rev5 Authorized → 20x`, `Rev5 Ready (Continuing Rev5)`), SOC 2 companies exploring Class A (`Class A exploration`), and new FedRAMP 20x entrants (`20x Initial Implementation`, `Rev5 Ready (Likely 20x)`), plus a path-unclear qualifier for `Rev5 Ready (Path Unclear)`. The prompt always carries every playbook (who, goal/next step, persona angles, allowed claims and avoid list) and today's UTC date, and tells the model to always apply the best-fitting one: first the matched frozen examples' `fedramp_segment`, then the conversation, then profile/company, using the closest fit when nothing points to one. There is no code-side segment mapping or cohort key. VDR/VER dates (December 7, 2026 adoption; March 7, 2027 grace-period end; corrective action plan for late certified providers) were checked against fedramp.gov on 2026-10-29; SOC 2 Class A wording and the $5,000 package are approved campaign positioning, not regulatory verification. Advisors, assessors, channel partners and investors keep their persona angles and get the playbook of the clients they serve. The prompt also forbids claims about what peers or other companies are doing, and when the latest message is our own outbound it asks for a natural follow-up rather than answering our own question. The lookup, sender isolation, calendar rules, summaries and public-comment prompts are unchanged; no schema change.

Profile header lookup in `linkedin/browser/nav.py` recognizes the exact SDUI `com.linkedin.sdui.profile.card.*Topcard` component on either a div or section before legacy selectors. This keeps connection status and invitation actions scoped to the target profile rather than sidebar recommendations.

Detailed module documentation for OpenOutreach. See `AGENTS.md` (imported by `CLAUDE.md`) for rules and quick reference.

## Entry Flow

`supervisor_safety.py` adds a persistent emergency-stop lane using the exact
local sender's `LinkedInProfile.stop_requested` (migration 0033). Startup requires
a known-clear flag before workers launch. A separate watchdog polls about every
15 seconds using its own bounded thread-local DB connection, independently of
Git and the restart timer. All supervisor subprocesses pass through a shared
launch gate and owned-process registry, including Git/install/migration commands;
stop latches cancellation, snapshots known descendants, terminates/escalates only
owned identities, then notifies. New launches are refused even during crash or
Git recovery. A persistent stop blocks future supervisor starts until explicitly
cleared; clearing alone never starts anything. Runtime transient DB outages are
unknown/retry states, not stop acknowledgements; unexpected control failures stop
owned work and propagate. Unobserved pre-existing orphans and unrelated processes
are intentionally outside ownership. `request_sender_stop` arms only an exact
sender and cancels pending restart, while `--clear --apply` clears only the latch.
Restart requests and consumption refuse a latched stop; Admin preserves concurrent
flag edits through locked selective saves and hidden original checkbox values.
Restart acknowledgement alerts use ops Slack, emergency shutdown uses the replies
channel (ops fallback); notification failure cannot delay process termination.
See `docs/sender-supervisor-stop.md` for deployment and live-proof requirements.
The extension reconciled with listener fix `ac6ec839` passed 1,729 isolated tests
plus 1,148 message previews (`artifacts/qa/campaigns/20260911T030401607352Z/`),
with unchanged source and approved JSON inputs and no shared DB/live providers.
This supersedes the feature-only 1,704-test run. A separate synthetic macOS
owned-process shutdown smoke also passed; neither exercise verifies deployed
remote Windows supervisors, the production migration, or live Slack delivery.

`daemon_supervisor.py` is the canonical normal process entrypoint. `make run`,
`make run-awake`, `run-openoutreach-awake.ps1`, and the Docker start script all
launch it. It supervises two independent children: the browser-backed LinkedIn
daemon (`manage.py` with no arguments) and the Gmail worker mapped from that
checkout's `LINKEDIN_USERNAME`. Either child is restarted independently, so a
LinkedIn/browser failure does not stop Gmail delivery. Terminal runs retain Git
polling and coordinated restarts after updates; immutable Docker startup passes
`--no-update`. `make run-linkedin` remains the explicit LinkedIn-only diagnostic
path and does not consume Gmail Tasks.

`LinkedInProfile.restart_requested` adds an independent DB control at that same
default 300-second poll. `--no-update` disables Git only; `--once` never consumes
a restart flag. Child crashes no longer reset or starve this control timer.
The supervisor requires one exact case-insensitive `LINKEDIN_USERNAME` profile,
without creating profiles or falling back to another active sender. The consumer
in `linkedin/supervisor_control.py` holds a PostgreSQL `FOR NO KEY UPDATE SKIP
LOCKED` row lock across child replacement and updates only the Boolean after an
explicit successful callback. No joined User/Campaign/Task locks are held. A
concurrent request writer waits until acknowledgement and then sets the flag for
the next poll; simultaneous consumers cannot both act on the same request.
Code update plus DB request coalesce to one restart in that poll. Only this
supervisor's LinkedIn and mapped Gmail processes are replaced; a running feed
collector is stopped and resumes under its existing scheduler. Pending flags
survive cancellations, launch failures and DB outages. A lost DB acknowledgement
after process launch can require another restart later, not an exactly-once
process action. See `docs/sender-supervisor-restart.md` for operator commands,
deployment bootstrap, and the distinction between launched and healthy workers.
The supervisor reconnects its own control DB connection per poll with bounded
connect/statement/lock timeouts and host-supported TCP keepalive settings; worker
connections and `.env` are unchanged. A narrowly recognized missing control
column is an uninstalled-migration warning, not permission to select another
sender or consume a request without restarting. Other unexpected schema/program
errors propagate. Cancellation is rechecked after replacement process polls;
failed or cancelled partial launches clean up new children without acknowledging.

`manage.py` (LinkedIn child / Django bootstrap + auto-migrate + CRM setup):
- Suppresses Pydantic serialization warning from langchain-openai. Configures logging: DEBUG level, suppresses noisy third-party loggers.
- No args → runs daemon: startup checks → `ensure_onboarding()` → validate `LLM_API_KEY` → `get_or_create_session(handle)` → set default campaign → `session.ensure_browser()` → `ensure_self_profile()` → GDPR newsletter override (marker-guarded) → `ensure_newsletter_subscription()` → `run_daemon(session)`.
- With `runserver` arg → auto-migrates, then delegates to Django CLI.
- Other args → delegates directly to `execute_from_command_line`.

### Startup Integrity Checks

Before the daemon does any work, `manage.py`'s no-args branch runs two
checks, both before `_ensure_db()`:

- `linkedin/version_check.py` — `check_for_updates()` runs `git fetch` and compares local `HEAD` to the current branch's upstream `@{u}`. When behind, a TTY session is prompted to pull and a headless run auto-pulls. A successful `git pull --ff-only` exits 0 because the process must restart on the newly pulled code; a failed pull logs loudly, posts `notify_error`, and exits 1. Non-git deployments are a silent no-op.
- `linkedin/env_check.py` — `check_env_vars()` logs one grouped summary of missing environment variables. Advisory only; never aborts startup.
- `linkedin/env_spec.py` — declared `EnvVar` registry consumed by `check_env_vars()`. This is the single source of truth for project-owned env vars, and `.env.example` is kept in the same order so drift is easy to spot.

## Onboarding (`onboarding.py`)

`ensure_onboarding()` ensures Campaign, active LinkedInProfile, LLM config, and legal acceptance exist. Four checks:

1. **Campaign** — interactive prompts for campaign name, product docs, objective, booking link. Creates `Campaign` owned by the onboarding operator.
2. **LinkedInProfile** — prompts for LinkedIn email, password, newsletter, rate limits. Handle from email slug.
3. **LLM config** — prompts for `LLM_API_KEY`, `AI_MODEL`, `LLM_API_BASE` → writes to `.env`.
4. **Legal notice** — per-account acceptance stored as `LinkedInProfile.legal_accepted`.

## Shared Versioned Campaign Messages

**Email start mode is fixed at creation:** The model guard refuses changing `Campaign.gmail_start_mode` on a campaign that already has enrollments or outreach. A one-off, explicitly authorized data correction to an existing campaign is not a reusable migration and does not permit opting other historical campaigns in; such corrections are recorded in local operation notes, not here.

### No-send campaign rehearsal

Run `.venv/bin/python scripts/qa_campaigns.py` with local PostgreSQL 17 tools
on PATH. This is a standalone test launcher, not a management command or daemon
lane. It refuses a pre-existing output directory and accepts no database URL or
live-send option. A fresh temporary cluster listens only on its private Unix
socket; the child has a sanitized environment, no dotenv loading, and guards
against private credential reads, external sockets, browser subprocesses, and
libpq connections to anything except that cluster. The exact owned cluster is
stopped before removal; a shutdown verification failure retains its files.

`tests/campaign_qa/` reads the current imported message JSON and tests each
audience for both Arian and Chuka. It separates explicit fixture-enrollment
render/freeze checks from CSV classification, real PostgreSQL lead storage,
campaign import, enrollment, and connection/acceptance/sequence handlers. A
recording transport replaces provider boundaries; normal message persistence
and task handlers remain in the isolated test DB. A simulated clock advances
through due times. Role-wording variations and pending/already-connected/reply/
dedup/missing-email/wrong-sender/missing-ICP cases supplement the existing
message-version, retry/uncertain-delivery, Gmail, and stop-policy regressions.
An upstream failure prevents downstream verification and remains a failing test;
the runner never changes production routing or marks failures as expected.

Ignored `artifacts/qa/campaigns/<run>/` contains `case_results.csv`,
`message_previews.csv`, `report.json`, detailed test output, and `run.json` with
input hashes and cleanup status. Exit zero means the included assertions passed,
not that live login, selectors, provider delivery, or inbox placement worked.
The test does not create production Campaigns/Tasks, alter the Sheet/review
ledger/message JSON, or start/trigger a production worker.

### Authoring and runtime boundaries

`Lead.icp` stores the operator's selected audience key in the existing field,
with a 160-character limit matching `CampaignMessageEnrollment.audience_key`
(`crm.0022_lead_icp_audience_length`). The migration widens storage only; it
does not reclassify leads or infer a cohort from `role_tag`. CSV seed parsing
validates shared keys against both explicitly imported JSON stores once per
CSV, preserves exact keys, retains recognized legacy aliases, and rejects
unknown nonblank selections before any seed writes. Existing nonblank lead
classifications are still not overwritten by seed import. Runtime enrollment
validates the selected key against the campaign's immutable version, not JSON.
Its Campaign query uses `select_for_update(of=("self",))`: the campaign pointer
is locked, while the immutable nullable version join is not a PostgreSQL lock
target. Production migrations are a separate deployment step; no QA command
migrates the live database or starts a worker.

Automatic LinkedIn follow-up startup skips an absent channel and warns/holds
a sequence whose step 0 is missing, without materializing later deliveries.
Blank first copy is unfinished, not authorization to send the second message
first. QA reports those cohorts separately as copy holds; a safe hold passing
is not full-sequence completion. Gmail handoff skips an absent channel normally
and otherwise retains its existing first-effective-step behavior. Explicit
delivery identities and invalid/missing audiences still fail closed.

`General ICP Messages` is the single shared, mutable authoring surface for
campaign connection notes, LinkedIn follow-ups, and Gmail steps. It is a draft,
not a runtime lookup table. Each row shows one complete ICP sequence in exactly
eight operator-facing columns:

```text
ICP, Connect Message, Followup Message 1, Email Subject 1, Email Body 1,
Followup Message 2, Email Subject 2, Email Body 2
```

`ICP` uses `Role | Company Size | FedRAMP Stage | Revenue Intent`. Revenue
Intent is one of `Direct agency`, `CSP ecosystem`, `Both`, or `Unclear`.
Confidence and evidence remain lead research metadata rather than separate
message audiences. The explicit importer derives the fixed FedRAMP Marketplace
CSP program identity, stable intent-specific audience key, role persona, and
FedRAMP segment from that label. General rows are shared copy; sender-specific
legacy variants are not represented in this tab.

The 2026-09-07 authoring consolidation reduced 266 role/size rows to 37
grouped ICPs (38 physical Sheet rows including the header): 13 Business
leaders, 13 Technical, and 11 FedRAMP-adjacent. Labels retain the four-part
schema, using the group as Role and `Any Size` as Company Size. All existing
stage/intent combinations remain; no code or database routing was added.
The ignored `artifacts/messages/icp-consolidation-2026-09-07/` directory holds
the complete pre-consolidation CSV/metadata/ledger, old-to-new label mapping,
merge decisions, and verified receipt. Conflicting optional message cells
were left blank, with their originals preserved for further copy review.
Identical retained content keeps its hash-matching review history. The four
business Initial Implementation first follow-ups subsequently replaced
`companies` with the approved `{role}` placeholder and were hash-reviewed;
no other business sequence fields were changed by that wording edit. The four
Initial Implementation adjacent first follow-ups were updated to the
user-approved customer/partner opportunity wording and hash-reviewed on
2026-09-07. A structurally valid import preview is not approval to
import an unfinished sequence. No shared JSON, lead assignments, immutable
versions, or active campaigns were changed by this consolidation.

`linkedin/general_icp_messages.py` expands each wide row into deterministic
connect, LinkedIn follow-up, and Gmail routes with canonical delays, then
validates placeholders, email pairs, audience identity, and route uniqueness
before producing program payloads and SHA-256 content hashes.

`linkedin/general_icp_review_status.json` is a separate checked-in,
operator-only review ledger. It keys each reviewed message field by the exact
four-part ICP label and stores the live cell SHA-256 plus reviewer and review
time. Exact edit times are recorded when known; date-only historical backfills
remain explicitly date precision. `review_general_icp_messages` strict-parses
the live tab and reports current, stale, missing, and untracked fields; its
explicit `--apply` mode changes only this ledger. Sheet row movement is safe
because row numbers are never identities. Neither runtime delivery nor the
Sheet-to-JSON importer reads the ledger.
The ICP authoring workflow inspects this ledger before every General Sheet task
and records each touched field only after Sheet readback and strict parsing.
The review command supplies the exact current modification timestamp for live
edits, preserves earlier modification data for unchanged approvals, and keeps
historical date-only backfills visibly lower precision.

The draft lifecycle has two deliberately separate command boundaries:

- `render_general_icp_messages` is a one-time migration/staging helper for the
  legacy Arian and Chuka role-persona rows. Without `--apply` it previews the
  wide rows and can write a local review CSV with `--output`. With
  `--apply` it creates or fills only a missing or completely empty
  `General ICP Messages` tab, applies the review layout, and refuses to
  overwrite an existing draft. It never changes the source tabs or the SQL
  database.
- `sync_general_icp_messages` is the only General Sheet-to-code boundary. It
  reads and validates the live tab, previews by default, and on `--apply`
  replaces `shared_programs` in the existing `linkedin/icp_messages.json` and
  `gmail/icp_emails.json` v2 stores. Runtime and campaign creation never read
  Google Sheets.
- `publish_general_icp_messages` reads only those checked-in JSON stores.
  Without `--apply` it reports the exact create/reuse/no-change version diff and
  performs no database writes. `--apply --published-by <reviewer>` creates or
  reuses content-addressed `MessageProgramVersion` rows inside one transaction.

`import_campaign` accepts an optional `message_program_key`. During campaign
creation or update it loads the current program from both JSON stores, creates
or reuses its immutable SQL snapshot, and assigns that exact version to
`Campaign.active_message_version` in the same transaction. Later Sheet or JSON
edits cannot change the campaign implicitly.

`MessageProgram` is the stable program identity. Each
`MessageProgramVersion` is an immutable published payload with its schema
version, content hash, reviewer, timestamp, and optional predecessor; model
guards reject updates and deletion. `Campaign.active_message_version` is the
explicit, separate choice of published copy for new campaign enrollment.
`CampaignMessageEnrollment` is one-to-one with a Deal and permanently freezes
that Deal's version, canonical audience, and operator. A later Campaign version
change does not move an existing enrollment.

`Lead.role_tag` stores operator-reviewed classification independently of the
long LinkedIn title. It does not construct or select a General ICP audience;
campaign cohorts remain explicit, manually authored classifications.
The `{role}` message token resolves that saved tag through the shared
`linkedin/message_roles.py` wording lookup, for example `CFO/Finance` to
`finance leaders`. Missing/blank tags use `companies`; unknown nonblank tags
raise `MessageRoleError`. The lookup never reads a title or audience label and
does not write lead records. General draft validation, the versioned renderer,
legacy LinkedIn/Gmail renderers, and independent drip manifests/rendering
support this token. Changing a tag or its wording affects only future
rendering, not an existing frozen delivery. Drip's separate manifest schema
and audience validation remain unchanged.

Drip accepts `{role}` in LinkedIn bodies and Gmail subjects/bodies and resolves
the shared lookup only when the selected copy uses the token. Role-free copy
does not validate role metadata. Resolution occurs when reconciliation first
materializes a `DripDelivery`; subsequent polls, retries, and replacement Tasks
reuse its frozen subject/body even if the lead's role tag later changes.

Campaign creation explicitly asks whether Gmail starts before or after LinkedIn
acceptance. `Campaign.gmail_start_mode` preserves `post_acceptance` on existing
records; `invitation_sent` requires a new version-bound campaign and exact sender.
Import requires the explicit choice and owner, previews with `--dry-run`, and
defaults new invitation-mode imports to disabled. Creation UI has no silent
selection. Model guards reject historical opt-in and mode/owner changes after
enrollment/outreach. Migration `linkedin.0031_campaign_gmail_start_mode` adds
only this setting and its constraints, not new lead/routing fields.

The invitation hook runs after commit of its exact sender/timestamp ledger.
`gmail.handoff` locks the Lead and Deal, freezes the first email from that stable
anchor, and reuses existing work on acceptance. A bounded startup pass recovers
only missing opted-in invitation work; it does not retry held/unclear sends or
move future Tasks forward. `WorkflowRun(name="invitation-gmail-recovery")` records
the exact sender/campaign scope, scanned/scheduled counts and last Deal ID so
bounded passes rotate past held rows and wrap to reconsider them without
starving later eligible invitations. A terminal lookup is not counted as queued.
Missing email starts an early lookup in the separate
enrichment worker, retaining the delivery's send clock. Expected no-address
results remain planned with a visible lookup-Task reason; later reviewed addresses
can use the same unsent delivery. Current Gmail's final boundary rechecks Task and
delivery due times, shared stops and campaign state, and invitation mode honors
the sender window. The Gmail worker preserves pending deferrals. Submission and
recovery lock Lead before Task/delivery. Existing post-acceptance sequences and
all frozen copy retain their identity. See `docs/gmail-sequence-plan.md` and the
review-gated `docs/connection-first-omnichannel-v1-rollout.md`; no deployment or
live pilot is implied by the implementation.

`linkedin/message_delivery.py` selects the exact operator-effective route,
uses a deterministic variant for the enrollment and step, mechanically renders
the supported lead/company/sender placeholders, and materializes an
`OutboundDelivery`. That row freezes channel, step key/index, variant, operator,
scheduled time, subject, body, media, and render hash before a durable Task may
perform the provider action. Only execution status, Task binding, and send
timestamps are mutable.
For Gmail, `{my_name}` uses the configured `GMAIL_OPERATOR_MAPPING.display_name`
with the canonical operator as fallback, matching the legacy Gmail renderer.
Chuka therefore signs as Eddy without changing enrollment/delivery ownership,
sender routing, or LinkedIn rendering. Existing frozen deliveries are reused
unchanged even if the configured display name changes.
`linkedin/message_delivery_runtime.py` validates the full Deal/enrollment/
version/audience/operator/step/variant binding and persists the same stable
audit identity beside provider messages.

For a Campaign with `active_message_version`, or a Deal with an existing
enrollment, the LinkedIn connect/follow-up and Gmail handoff/worker paths are
version-bound. They must use the frozen `OutboundDelivery`; missing, partial, or
mismatched identity fails closed, retries reuse the same delivery, and later
steps stay on the enrollment's original version. Bound execution never rereads
the mutable Sheet, `linkedin/icp_messages.json`, or `gmail/icp_emails.json`.
Both JSON files use a v2 envelope: generated shared campaign copy lives under
`shared_programs`, while transitional sender-specific rollback copy lives under
`sender_icps`. The hidden legacy sender tabs and `sync_icp_messages` manage only
`sender_icps`; they never read the General tab or alter shared programs.

## Profile State Machine

`enums.py:ProfileState` (TextChoices) is the legacy per-Lead/per-Campaign outreach automation state machine: QUALIFIED, READY_TO_CONNECT, PENDING, CONNECTED, COMPLETED, FAILED. It is not the canonical sales pipeline. In particular, COMPLETED means an automation sequence finished and never means Closed Won. Pre-Deal states are url_only (no description) and enriched (has description). `Lead.disqualified=True` is permanent account-level exclusion. LLM rejections are FAILED Deals with "Disqualified" closing reason (campaign-scoped). Stale project-sent invitation withdrawals are operational FAILED Deals with closing reason "Failed"; they do not globally disqualify the Lead.

`crm/models/deal.py:ClosingReason` (TextChoices): COMPLETED, FAILED, DISQUALIFIED. Used by `Deal.closing_reason`.

## Task Queue

### Feed Engagement Lanes

High-signal feed alerts expose separate context, Like, and human-approved public-comment workflows through the existing `/api/slack_enrich` endpoint. Alert blocks show the post date first, the author in a header, the post body, analysis context, and one action row with `Open post`, `Post context`, `Like`, and `Comment on LinkedIn`; the endpoint acknowledges the URL-only Open interaction so Slack does not show an error. The shared endpoint merges each feed module's registries and delegates without branching on workflow details.

`api/slack_feed_context.py` owns the read-only Post context modal. It reads the complete saved `LinkedInFeedPost` plus observations through raw SQL, renders the full post first across multiple Slack-safe sections without truncation, then shows author, post link, saved analysis, collection timestamps, and per-sender sightings. Its `Generate AI summary` action refreshes only that modal and uses the existing Vercel `LLM_API_KEY`, `AI_MODEL`, and optional `LLM_API_BASE`; summaries are transient and do not create CRM state.

`api/slack_feed_like.py` owns a compact sender selector and creates an independent sender-scoped `feed_like` task. The main daemon claims it with the same ownership and off-hours rules as feed comments, then calls the existing `ensure_feed_post_liked` Playwright action on the exact post. Reaction-control discovery polls for delayed rendering and supports both LinkedIn's `Reaction button state` label and state-bearing `aria-pressed` variants while excluding comment-level Like controls. Live reaction state makes retries idempotent: `no reaction` is clicked and verified, an existing Like is a successful no-op, a different reaction is preserved, and ambiguous state fails closed. `linkedin/feed_like_slack_status.py` updates only the Like status block, so existing comment status remains intact.

`api/slack_feed_comment.py` owns comment action parsing, modal context, sender selection, AI drafting, raw-SQL task/ledger enqueue, and pending-only cancellation. Submit closes the modal, creates a sender-scoped `feed_comment` task plus `LinkedInFeedComment`, and edits the original alert in place with an inline queued status and `Cancel queued comment`. `api/slack_feed_common.py` provides compressed source-block transport and source-message update fallback for the independent Vercel feed modules. `linkedin/feed_slack_status.py` preserves those blocks and replaces only the single feed-comment status block. The matching sender daemon replaces the queued state with sent, failed, uncertain, or skipped and removes the cancel control. Status delivery prefers the interaction `response_url` and falls back to `chat.update` on the original channel/timestamp; it never creates a Slack thread reply. The daemon permits the task through off-hours sleeps, opens the exact collected post, and submits through Playwright UI only. After typing, the action searches six nearby comment-composer ancestors for explicit submit controls and text-only `Post`/`Comment` variants. The bounded search reaches LinkedIn's deeply nested current Comment submit while excluding post-level controls outside the composer. Submit verification then polls rendered LinkedIn comment items, including the signed-in renderer's `replaceableComment_urn:li:comment` component, for the draft text while explicitly excluding text that remains in the editable composer. Chuka is shown as Eddy in Slack but remains canonical in payloads. The ledger records queued/running/sent/failed/uncertain/skipped state and is stamped immediately before the submit click, so duplicate sent/uncertain attempts and recovered post-submit tasks fail closed. Long drafts still use `human_type`'s configured per-keystroke cadence; its Playwright timeout is derived from text length and the selected delay so normal human-speed comments are not cut off at 30 seconds. The ledger is read-only in Django Admin. `manage.py run_feed_comment_once --handle <django-username>` provides a bounded live-QA path: it verifies the authenticated LinkedIn identity, claims exactly one due matching `feed_comment`, and never claims other daemon task types. These workflows reuse the existing Slack app, endpoint, and Vercel DB/Slack/LLM env vars.

Queue, cancel, and daemon outcome states explicitly update the source alert through the interaction response URL, falling back to `chat.update`; failures are logged instead of silently creating a separate status message.

Successful AI comment drafts increment a transient `comment_revision` in modal metadata and use a new comment input block ID. Slack preserves entered values when both block and action IDs match, so changing only `initial_value` leaves blank or old text visible. Loading/error updates retain the current input identity and sender selector; successful regeneration replaces only the editor. Parsing still finds the stable body action ID, and empty-comment validation targets the current input block. Drafting performs no enqueue or posting. Focused Slack regressions simulate Slack's preserved input state across blank/typed drafts, repeated generation, manual edits, model failure, sender selection, and submission.

The draft-replacement fix was deployed to Vercel production on September 14, 2026 as `dpl_8SS6tSFJa2pWCBnYz9QNEEuSe1Jm`, using the prior production source plus only the comment-module change. Package validation passed 78 Slack tests and the production handler passed an unsigned-request smoke check; this does not constitute a live Slack modal or LinkedIn posting test. The deployment receipt is under `artifacts/qa/slack-comment-draft-2026-09-14/`. On September 15 the user approved publishing both Slack edits to main; the combined tree passed 133 isolated Slack/feed regressions and 3 offline browser checks after incorporating main's feed-recovery updates. These changes require no migration or Gmail scheduling change; a Git push does not itself prove production rollout.

New feed-comment tasks receive a 60-second scheduling grace period, giving the operator a usable pending-only cancellation window before a sender daemon can claim the task.

Each approved feed-comment task also runs the isolated `linkedin/actions/feed_like.py` action before comment submission. It polls for the exact post's primary reaction control and reads either the live `Reaction button state` ARIA label or an explicit `aria-pressed` state: `no reaction` is clicked and polled until `Like`, an existing `Like` is a successful no-op, and any other reaction is preserved. Comment reaction controls are excluded; component UUIDs and CSS classes are never used for state. Expected Like failures and unverified clicks are logged and reflected in the eventual Slack sent status, but fail open so the human-approved comment still proceeds.

Persistent queue backed by `Task` model. Worker loop in `daemon.py`: `seconds_until_active()` guard pauses outside active hours/rest days → atomically claim the next sender-owned task by priority/fairness → set campaign on session → RUNNING → dispatch via `_HANDLERS` dict → COMPLETED/FAILED. Manual replies are first; a sweep overdue beyond `CONNECTION_SWEEP_MAX_QUEUE_DELAY_MINUTES` receives bounded fairness; status summaries are next; due follow-up/connect delivery precedes normal maintenance. Failures are captured by `failure_diagnostics()`. `heal_tasks()` reconciles on startup and recovers only this sender's running browser tasks older than `TASK_RUNNING_STALE_MINUTES`; it never globally resets another sender's task.

Low connect-pool notifications are post-action signals. A completed connect task must have written a matching sender/campaign `ActionLog.CONNECT` since that task started before `CONNECT_LOW_POOL_THRESHOLD` is evaluated. Empty tasks retained by older active campaigns therefore cannot emit restart-time low-pool alerts.

Task types (handlers in `linkedin/tasks/`, signature: `handle_*(task, session, qualifiers)`):

1. **`handle_connect`** — Unified via `ConnectStrategy` dataclass. Regular: `find_candidate()` from `pools.py`; freemium: `find_freemium_candidate()`. Unreachable detection after `MAX_CONNECT_ATTEMPTS` (3). When the selected Deal is version-bound, the handler creates or reloads its `CampaignMessageEnrollment`, materializes the `linkedin_connect` `OutboundDelivery`, waits until its frozen schedule, and uses only its frozen body; connect deliveries reject subjects and media. Missing audience/version routes fail closed, and status changes are recorded on the same delivery. Only an unbound Deal calls the legacy JSON-backed `build_connection_note`. The More-menu fallback recognizes native links/buttons and LinkedIn's ARIA-button `<div role="button">` variant; connect issue rows keep the requested lead ID as identity and store the browser's query-bearing URL only in metadata.
2. **`handle_sweep_connections`** — Account-wide but sender-scoped by `Task.payload.operator`. Each sender daemon claims only its own sweep row and visits that logged-in account's `mynetwork/invite-connect/connections/` once per `CONNECTION_SWEEP_INTERVAL_HOURS`. The default incremental path derives browser depth from the latest successful sender `WorkflowRun(name="connection-sweep")`, bootstrapping from the most recent legacy completed sweep and applying `CONNECTION_SWEEP_OVERLAP_HOURS`; the oldest PENDING invitation never controls recurring browser depth. The scanner extracts each rendered/virtualized batch in one browser-side call, accumulates by public ID, and stops at the connection-date cutoff, idle end, `CONNECTION_SWEEP_MAX_SECONDS`, or `CONNECTION_SWEEP_MAX_ROUNDS`. The hard budget covers acceptance processing as well (with at most one in-flight acceptance allowed to overrun). Complete runs advance the watermark; incomplete runs write `WorkflowRun(name="connection-sweep-incomplete")`, preserve the target cutoff, and retry after `CONNECTION_SWEEP_INCOMPLETE_RETRY_MINUTES`. Empty selectors are incomplete rather than a false watermark. After Playwright work the handler recycles the DB connection, cross-references all sender PENDING Deals by public ID, and transitions matches to CONNECTED. An active Campaign then receives the normal LinkedIn/Gmail post-accept work; a finished historical Campaign records the acceptance only and every current enqueue/executor boundary refuses to resurrect its retired sequence. `ENABLE_INCREMENTAL_CONNECTION_SWEEP=false` restores the legacy cutoff while keeping hard runtime bounds; `ENABLE_SWEEP_CONNECTIONS=false` disables the lane. Plain accepted invites are not posted individually to Slack; accepted-and-replied leads still post. Sweep completion no longer posts send-count status; that lives in the hourly account-agnostic `status_summary` task.
3. **`handle_follow_up`** — Per-profile, gated by `ENABLE_FOLLOW_UP` and the follow-up rate limit. A version-bound Task must name the exact frozen `linkedin_followup` delivery and carry matching enrollment/version/audience/operator/step/variant identity. The handler validates that identity before rate-limit or no-thread rescheduling, uses only `frozen_body` and `frozen_media`, records the delivery audit identity on the persisted `crm.Message`, and creates the next delivery from the same enrollment/version. Retry rebinds the same delivery; missing or mismatched identity fails closed. Only an unbound Task sends rigid ICP sequence steps from `icp_messages.json`; its queued `payload.icp` freezes legacy template routing, and absent legacy values use `resolve_icp(lead)`. Payloads may carry `sequence_name`, `channel`, and `step_index`; missing legacy values default to `linkedin_connect_followup` / same channel / `0`. Owner scoping compares outbound `Message.sender` values through `linkedin.operators.resolve_operator`, so new LinkedIn display variants such as `"athena aghdami"` must be added there. Stop checks are DB-local only via `linkedin.tasks.stop_checks.automation_stop_reason`: inbound LinkedIn/Gmail message, existing `crm.Meeting`, disqualified lead, or suppression. On ordinary text send failure it re-enqueues the same step in 24h. On non-final success it records `ActionLog`, persists an outbound `crm.Message`, and enqueues the next step after that step's `delay_hours`, normalized into configured active hours/rest days, while keeping the Deal `CONNECTED`; final LinkedIn success marks the Deal `COMPLETED` but does not stop an already-queued Gmail lane. Step-level dedup for a non-final already-sent step keeps the Deal `CONNECTED` and ensures the next step is queued; only a final-step dedup marks `COMPLETED`. Post-send retries only retry the state write so a dead DB connection cannot double-count the action or duplicate the next-step Task. Gmail sequencing is scheduled from post-accept paths (`handle_connect`, `handle_sweep_connections`, and the no-reply backfill command) through `gmail.handoff.maybe_schedule_gmail_sequence`; it queues either `enrich_email` or `gmail_follow_up` when `Campaign.enable_gmail=true`, the operator has a Gmail mapping, and no local stop condition exists. LinkedIn and Gmail are fail-open lanes: one failed/skipped task does not block the other, Gmail scheduling exceptions are logged and swallowed at the LinkedIn boundary, and templates must be standalone rather than referencing a previous channel-specific send. Versioned LinkedIn media is the frozen JSON-list from General copy and supports at most one validated GIF/MP4 under the same approved root as legacy media. The legacy JSON path retains its `{demo.gif}` / `{add demo.gif}` attachment handling and sender-tab sync. `sync_icp_messages --push/--pull` continues to round-trip only the legacy Arian/Chuka JSON surfaces; it never publishes General copy.

ICP blocks can declare a media registry such as `"media": ["demo.gif"]`; `{demo.gif}` and legacy `{add demo.gif}` placeholders attach at most one validated GIF or MP4 from `assets/follow_up/`. Missing, invalid, unsupported, empty, or oversized media fails closed rather than silently becoming text-only. The media branch resolves an exact member URN and uses the strict one-route uploader described below. After attachment readiness and body typing, its final callback rechecks Campaign/Deal state, drip ownership, sender ownership, and the shared persisted stop policy immediately before the only Send click. A proven technical pre-submit failure retains the existing 24-hour retry, a final-guard block does not retry, and post-click ambiguity raises `LinkedInMessageSubmissionUnclearError` so the Task fails without sequence advancement or automatic resend. Confirmed media sends persist the validated media identity in `crm.Message.raw`.

Current media Tasks also lock the Lead and persist a Task-payload submission marker immediately before that click. The locked callback reruns final stop, ownership, sibling-uncertainty, and sent-evidence guards, so same-operator campaign Tasks cannot cross the boundary concurrently. After LinkedIn confirms the send, the handler re-reads the exact media-bearing Message and refuses action/state/successor advancement if persistence is absent or unverifiable. `heal_tasks` sends stale running markers and failed post-confirmation markers through `linkedin/tasks/follow_up_submission.py`: exact evidence requeues with its marker and sequence payload intact for normal sent-step dedupe/successor bookkeeping, while a marker without evidence becomes failed/unclear and suppresses same-operator catch-up replacement for that Lead. The handler applies the same Lead/operator uncertainty guard to already-pending sibling Tasks; another operator remains independent. Pre-submit stale current Tasks keep the ordinary pending reset.
4. **`handle_manual_reply`** — Slack-to-LinkedIn reply lane. Slack modal submit inserts a `manual_reply` Task with `lead_id`, `operator`, `message`, Slack message coordinates, and original Slack blocks. The queued Slack status includes a cancel button backed by the Vercel endpoint; cancel deletes only a still-`pending` task, and reports if the daemon already started claiming/sending it. `Task.objects.claim_next()` atomically flips the selected task from `pending` to `running`, so a successfully cancelled reply cannot still be sent by a daemon that had only read the row. The daemon claims manual replies ahead of normal outbound work, scoped by `payload.operator`, and sends through the same logged-in Playwright page via `send_raw_message`. Manual replies use the direct-thread UI composer with human typing and deliberately disable the Voyager API fallback, so a UI send failure fails the task instead of sending instantly. Manual replies bypass active-hours sleeps when due; while no reply is currently due, the daemon caps sleep to `MANUAL_REPLY_POLL_SECONDS` (default 60) during both active and off-hours so newly queued replies are picked up quickly without running normal off-hours automation. Manual replies do not consume connect/follow-up quotas, do not advance sequences, and do not change Deal state; the durable outreach side effect is the outbound `crm.Message` with a `manual-reply:` synthetic external id. Before sending, the handler checks that same `crm.Message` ledger for an existing same lead/operator/body manual reply and skips duplicates, covering the crash-after-send/before-task-complete window. Slack sent/failed acknowledgements are best-effort via `chat.update` on the original notification, falling back to the interaction `response_url`.
5. **`handle_status_summary`** — Account-agnostic hourly ops summary. Any daemon may claim the `status_summary` task, post one Slack snapshot for every reportable expected sender, and enqueue the next run for one hour later. Each line item is per sender: invites sent today, LinkedIn follow-ups today, email follow-ups today, manual replies today, newly accepted since the previous status task window, connect tasks run today, and qualified remaining. Senders with no heartbeat for the active day, or whose connect lane is blocked by daily/weekly limits, are omitted; if every sender is omitted, the task reschedules without posting Slack. The task is seeded during daemon startup and is allowed through active-hours sleeps like manual replies so status does not depend on a connection sweep, but it suppresses Slack posting when normal outreach is intentionally inactive: outside active hours/rest-day windows and no pacing catch-up lane is open for any sender.

## Drip Campaigns (`drip/`)

Current version-bound LinkedIn follow-ups and the strict media sender share one submission path: final delivery-identity validation, attachment evidence plus delivery audit metadata in the same Message, and exact identity-matched recovery. Quota deferrals retain the bound delivery, while confirmed-send recovery bypasses quota solely for successor/state repair. The isolated campaign QA suite exercises these interactions alongside drip attribution/media, discovery, and Gmail/supervisor regressions. Legacy Gmail template loading unwraps only `sender_icps` from the v2 JSON envelope; it never interprets `shared_programs` as sender templates or consults them for bound execution.

Startup follow-up catch-up is missing-work recovery, not cadence acceleration: existing sender-scoped pending/running follow-up Tasks retain their schedule and complete payload. Missing work goes through `enqueue_follow_up` so bound Tasks carry the exact frozen identity and program-derived due time; held/interrupted deliveries are not rebound. Before a bound follow-up sends, the handler honors the later of its Task and delivery due dates, deferring the same frozen step when claimed early. Explicit-delivery enqueue and Task rebinding may extend but cannot shorten the delivery delay, and the locked transition into `sending` rejects future LinkedIn follow-up deliveries as a final safeguard. An existing `sending` delivery without confirmed-send evidence requires reconciliation rather than automatic retry. Confirmed-send recovery remains bookkeeping-only. A human-confirmed not-sent incident may be reconciled separately with the sender stopped and campaign disabled, exact locked Task/delivery identity checks, preserved before/after evidence, and no copy/enrollment changes; it is never inferred from missing database receipts. The socket-only QA runner includes `test_follow_up_schedule.py` and the full startup-healing regression suite; none of these tests access the production database or provider sessions.

The drip subsystem is implemented in this repository as a separate Django domain, not as another repository and not as another state inside the current connection/post-connection campaign. It deliberately reuses only the persistent `linkedin.Task` transport and existing provider runtimes. `DripCampaign`, immutable `DripCampaignVersion`, `DripEnrollment`, independent `DripLane` rows, frozen `DripDelivery` rows, immutable Gmail `DripTrackedLink` rows, and `DripDeliveryAttempt` submission-boundary ledgers own the lifecycle. Drip never advances, completes, or fails `Deal.state`. A database constraint permits only one nonterminal drip enrollment per Lead across every drip campaign, one lane per enrollment/channel, and one delivery per lane/theme/step; conditional recipient-owner and LinkedIn-member-URN constraints prevent two nonterminal lanes from owning the same provider recipient, including duplicate Lead rows for the same member.

**Manifests and reviewed enrollment.** New publications use schema-v3 JSON manifests carrying ordered themes for canonical ICPs, the same canonical sender set across each audience, shared intent, and independent sender-specific `linkedin`/`gmail` renditions. A LinkedIn step may declare one optional `media` object with `type: gif|video` and a file under `assets/follow_up/`; Gmail steps reject media. A Gmail step may optionally declare one reviewed first-party `link` (`key` plus exact Boundera HTTPS URL) and exactly one `{tracked_link}` body placeholder; LinkedIn steps reject links. Validation rejects duplicate JSON keys, noncanonical ICPs/operators, unknown fields/placeholders, invalid delays, empty present renditions, LinkedIn subjects, any Gmail subject that differs from the first subject for that sender/audience, invalid media, missing or duplicate tracked-link placeholders, literal reserved `ref=oo_` values, existing `ref` query keys, credentials, ports, and non-Boundera hosts. Media normalization adds the validated reference, MIME type, byte size, and SHA-256 to the immutable snapshot and campaign content hash, so changing the file bytes creates a different version. Publication stores the normalized immutable snapshot plus its SHA-256 content hash; disk changes never mutate an enrolled version, and already stored older-schema snapshots continue through their frozen database manifest without republishing. `validate_drip_campaign` is read-only. `publish_drip_campaign`, `enroll_drip_campaign`, `review_drip_handoff`, and `reconcile_drips` are no-write by default and require `--apply` for mutation. `plan_drip_enrollments` requires an exact canonical operator, repeated explicit Lead IDs, and a private schema-v2 review artifact; apply revalidates its hash, published version, Lead snapshot, eligibility, and human reviewer before creating anything. A LinkedIn artifact also freezes the canonical profile URL and exact `fsd_profile` member URN only after the Lead URL/public identifier and embedded Voyager URL/public identifier/URN agree, no other Lead owns either identifier, and the selected operator has positive sender evidence. Its PostgreSQL lock targets only the campaign row while the nullable active-version relation is joined, avoiding an invalid `FOR UPDATE` on the outer-join side. There is no ICP-wide auto-enrollment path.

**Independent handoff and ownership.** Every enrollment has one LinkedIn lane and one Gmail lane. A lane keeps the frozen canonical operator, provider account, sender/Send-As identity, recipient identity, exact LinkedIn member URN when applicable, exact handoff evidence, and its own theme anchor. LinkedIn handoff requires a connected/completed Deal with same-operator positive attribution, no live current `follow_up` Task for that Lead/operator, no unresolved current LinkedIn media submission for that Lead/operator, and the exact persisted final `linkedin_connect_followup` message for the current frozen ICP template length; positive attribution is either `invitation_sent_at` plus the same canonical `invitation_sender` and no withdrawal, or a canonical-owner outbound Message whose `daemon-send:` identity binds that exact Deal and operator. Campaign ownership alone is never sender proof. Gmail handoff requires every current `gmail_fallback` step exactly once, no live current Gmail/enrichment Task, exact account/Send-As ownership, one safely mailbox-scoped raw thread ID, one original subject, and valid RFC Message-ID/References continuation metadata. A current Gmail Task whose durable submission marker has no exact persisted automation-key Message, or a current LinkedIn media Task whose marker lacks its exact media-bearing Message, is an unresolved provider outcome and blocks that channel's handoff until a human reconciles the evidence. The narrow `review_drip_handoff --not-applicable` path is only for a channel sequence that truly never ran; any unresolved Gmail or LinkedIn media submission, current raw automation key, legacy `gmail-send:` evidence, LinkedIn sequence evidence, or live current Task blocks that attestation. Evidence appearing after an earlier `not_applicable` review also blocks either channel's handoff. The Lead is locked before enrollment/lane state. Once `handed_off_at` exists, `drip_owns_channel()` remains true through pause, stop, or completion, and current connect/follow-up healing plus Gmail handoff/enrichment/send paths fail closed rather than silently reclaiming the channel.

**Reconciliation and timing.** `reconcile_drips` runs one finite database-only pass under a PostgreSQL transaction advisory lock and Lead-first row locks. It never opens a browser, calls Gmail/LinkedIn, sleeps, or loops as a service. Dry-run returns deterministic JSON decisions without writes. Apply checks the shared stop policy, evaluates the two handoffs independently, skips omitted channel renditions explicitly, advances completed themes, freezes rendered copy plus any normalized LinkedIn media metadata into `DripDelivery`, and links at most one outstanding Delivery/Task to each lane. For a structured Gmail link it generates 128 random bits as `oo_<22 URL-safe characters>`, freezes the final attributed URL in the body, and creates its immutable `DripTrackedLink` before the Task inside the same transaction. A terminal Task left on a planned/queued delivery is safely detached and the same frozen Delivery, media identity, and tracked-link reference may receive a new Task only while campaign/enrollment/lane controls are active; a running Task is never detached. First-theme timing uses `max(enrollment.activated_at, current_sequence_completed_at)`. Later same-theme steps use the previous successful same-channel `sent_at`; the next theme starts fresh at the preceding theme's final successful send. Gmail due times remain channel-local and browser-hour independent. LinkedIn due time is an absolute deterministic value: take the later of the manifest minimum and the reconciliation pass snapshot, then move it only forward to the same or next active-hours/rest-day window. This prevents scheduler metadata from preceding the exact same-channel `sent_at + delay` minimum while still making overdue work wait for the next eligible browser window. Apply records aggregate `WorkflowRun(name="drip-reconcile")` evidence. No reconciler schedule is installed by the code change.

**Stop semantics.** `linkedin.tasks.stop_checks.lead_automation_stop_reason()` reads only persisted local state: inbound LinkedIn/Gmail `crm.Message`, qualifying persisted `crm.Meeting`, `Lead.disqualified`, and suppression. It does not query providers, Granola, Gemini, or live conversations. Current and drip enqueue/handler boundaries recheck this policy, and drip executors recheck immediately before the provider submission boundary. Newly created inbound messages from LinkedIn persistence and Gmail context ingestion schedule an after-commit callback that retires resolvable pending current automated messaging work and atomically stops the enrollment, both lanes, planned/queued deliveries, and pending drip Tasks; `manual_reply` is not retired. The accepted tradeoff remains the ingestion window: Gmail replies are unknown until context sync persists them, and LinkedIn replies are unknown until the realtime listener/backfill persists them.

**Execution.** `drip_linkedin` has payload `{"delivery_id": ..., "operator": ...}` and is claimable only by the matching existing sender daemon. The daemon still needs one active Campaign for its existing session and `ActionLog` contract; after clean-slate cutover this is an empty sender-owned runtime anchor, not a traditional outbound cohort. Current follow-up/connect work precedes drip in queue priority. The executor validates frozen ownership, exact sender-attributed connection proof, URL/public-identifier/profile/URN coherence, frozen media completeness, stop/timing/predecessor state, and the account-wide follow-up limit at reservation and again at the immediate pre-click attempt boundary. If media exists, execution resolves the approved asset and rechecks its frozen kind, MIME type, size, and SHA-256 before browser mutation; missing, invalid, or drifted bytes return the Delivery to planned state and pause the lane rather than scheduling repeated attempts. Its single direct-message UI route is addressed only by the frozen member URN; it never calls mutable Lead-to-URN resolution. The uploader attaches the optional media, polls attachment and Send readiness, types the body, runs the transactional submit callback after upload immediately before the only Send click, and has no popup or media-API fallback. Confirmed success persists the frozen recipient plus media evidence in `crm.Message.raw` alongside `ActionLog`, Delivery, and Attempt without changing the Deal. A proven pre-submit failure releases the same Delivery for a later reconciliation; a possibly submitted or stale post-boundary attempt becomes `unclear`, pauses the lane, and is never automatically rerouted or retried. This attachment capability is deliberately limited to post-connection current follow-ups and LinkedIn drip: connection-request notes, Gmail, and native LinkedIn voice messages remain text/no-media paths. (Gmail file attachments are a separate mechanism, `email_assets`, below; Gmail rows still reject `media`.)

`drip_gmail` is excluded from LinkedIn claims. The canonical normal startup is `daemon_supervisor.py`, which launches a separate `run_gmail_worker --account <mapped-account>` child for the checkout's resolved mailbox and supervises it independently from the browser daemon. The account-scoped worker atomically claims both current `gmail_follow_up` and `drip_gmail` Tasks for every configured operator/Send-As alias routed through that OAuth mailbox. The drip executor either continues the exact inherited sender-mailbox thread using its raw thread ID, original subject, final canonical delivered RFC `Message-ID` as `In-Reply-To`, and accumulated `References` chain, or opens a new thread only after reviewed `not_applicable`; every later drip Gmail delivery continues the lane-owned sender-mailbox thread. During reservation, any tracked-link ledger must belong to that delivery, its exact URL must occur once in the frozen body, and no foreign reserved reference may appear; mismatch fails before provider submission. Confirmed sends copy concise tracked-link evidence into `crm.Message.raw`, while the immutable link row remains authoritative. It persists provider message/thread/RFC IDs separately and never changes LinkedIn or Deal state. Stale recovery returns known pre-submit work to retryable state and turns a post-boundary unknown into `unclear`.

**Gmail RFC threading.** Gmail may replace the `Message-ID` supplied in a MIME request. After a confirmed provider submission, `GmailClient` reads the sent message metadata, requires one strict provider RFC header, and returns that canonical stored value; current and drip persistence validate the delivered parent and every stored Reference before continuation. These guarantees preserve the sender mailbox's provider thread and RFC ancestry; recipient-side conversation grouping and inbox/spam placement remain controlled by the recipient's mail provider. Current Gmail Tasks persist `gmail_submission_attempted_at` in their payload immediately before provider execution. A marker without its exact outbound automation-key Message becomes failed, permanently blocks automatic recreation, and blocks drip handoff. A marker with that exact Message can be requeued only to run the sent-step dedupe path, heal a missing successor from the persisted `sent_at`, and complete bookkeeping without resending. Drip uses its attempt ledger to mark an unresolved delivery `unclear` and pause its lane instead.

**Gmail delivery identity.** Send-As aliases are outbound identities, not assumed inboxes. Each operator uses a verified same-person `@boundera.io` Reply-To inside the connected OAuth mailbox: `ariant@boundera.io`, `leili@boundera.io`, `athena@boundera.io`, or `eddy@boundera.io`. OAuth setup and runtime validation require both From and Reply-To identities to belong to that mailbox. Context ingestion watches the full live mailbox identity set, attributes either configured identity to the exact operator, and Granola matching treats both static identity sets as internal.

**Operations and current status.** Django Admin exposes campaign and enrollment pause/resume/stop controls, lane-level pause/resume/stop controls, and read-only version/delivery/attempt evidence. `drip/campaigns/README.md` documents the dry-run-first operator workflow. `retire_legacy_outbound` is the one-time clean-slate production cutover: default mode writes a private exact-state review artifact; apply requires that unchanged artifact, a reviewer, and `--confirm-processes-stopped`. It rejects local supervisors/daemons/Gmail workers, fresh sender heartbeats, every running target Task, state drift, table-lock contention, and any pre-existing reserved runtime Campaign name. Under one PostgreSQL transaction it exclusively locks Task/Campaign/Deal/profile/user ownership state, terminally completes only pending current `connect`/`check_pending`/`follow_up`/`gmail_follow_up`/email-or-phone-enrichment Tasks in the explicit Arian/Athena/Chuka/Leili scope, finishes their active historical Campaigns, and creates empty active `Drip Runtime - Arian` / `Drip Runtime - Chuka` anchors. Leads, Deals, Messages, historical Campaign rows, and non-current lanes such as manual replies, sweep, feed, status, and discovery are preserved. Exact prior Task/Campaign values stay in the mode-0600 plan and every retired Task records reviewer and plan digest; reserved names prevent a second application. The code, migrations, routing, executors, guards, and automated tests are implemented. A controlled internal two-theme provider QA completed across LinkedIn and Gmail; it is not a production cohort. This repository change does not include a production campaign manifest, publish or enroll production Leads, or install a periodic reconciliation job.

## Email Attachments (`email_assets/`)

Reusable, provider-independent email attachments for version-bound campaign Gmail steps and one-off draft emails. Runbook: `docs/email-attachments.md`.

- **Models** (migration `email_assets.0001`, additive). `EmailAsset` names one provider file (`provider`, `provider_file_id`, canonical `source_url`), the attachment `filename`/`mime_type`/`size_bytes`, the provider bytes' `sha256` last registered or refreshed, and `approved_sha256`/`approved_by`/`approved_at`. A check constraint makes `approved` imply `approved_sha256 == sha256`; `is_sendable` requires both. One asset per provider file. `LeadEmailAsset` maps (Lead, slot) to one asset, unique per Lead and slot; many Leads can share one asset (several contacts at one company receive one approved PDF).
- **Providers** (`email_assets/providers/`). `AssetSource` protocol: `parse_link`, `metadata`, `download`, `access_hint`, `view_link`; `AssetSourceError.code` is `not_found|permission|unsupported|too_large|unavailable`. Google Drive is the first provider: the service account in `GOOGLE_SHEETS_CREDENTIALS_PATH` with `drive.readonly`, `supportsAllDrives`, 60-second HTTP timeout. Files stay private and are shared with the service account as Viewer; no Gmail OAuth scope changes. Native Google Workspace files are refused because their exports are not byte-stable; trashed files are `not_found`.
- **Files** (`files.py`, pure). `AttachmentFile` proves on construction that bytes match their SHA-256, type allowlist (PDF, PNG, JPEG, GIF, DOCX, XLSX, PPTX), magic signature and safe filename/extension. Per email: at most 5 files and 18 MiB of attachment bytes; filenames unique.
- **Step requirements** (`requirements.py`, pure). A published Gmail payload row may carry optional `attachments: [{"slot"|"asset": key, "required": bool}]`. `linkedin/general_icp_json.py` accepts it on JSON rows and carries it through a new trailing long-form `Attachments` column; `GeneralMessage.payload()` and the stored version omit the field when empty, so attachment-free programs keep their content hashes (verified for all three current programs). `index_message_version` treats it as an optional field, rejects it on LinkedIn channels and requires the canonical form; `PublishedMessage`/`SelectedMessage.attachments` expose it, and `delivery_attachment_requirements(delivery)` re-selects the delivery's exact frozen route. The eight-column Sheet layout refuses programs that use it, like `media`. `OutboundDelivery` and its `render_hash` are unchanged.
- **Approval** (`services.py`; commands `register_email_asset`, `approve_email_asset`, `refresh_email_asset [--retire]`, `assign_email_asset [--remove]`, `show_email_asset [--check] [--download]`; all preview without `--apply`). Registration downloads and hashes the file and leaves it awaiting approval. Approval requires the full reviewed `--sha256`, refetches, and refuses if the bytes changed. Refresh records changed bytes and returns an approved asset to review; it is applied to the locked current row with `update_fields` limited to provider facts, so a concurrent retirement or approval survives. Approval writes only if the locked row's status, hashes, type and filename still match what was observed before the download. Assignment takes Lead IDs or an exact, normalized company name inside one campaign. Admin offers paste-a-link registration (fetch in form validation) plus approve/refresh actions; assets cannot be deleted there. Admin change-saves write only the edited `name`/`notes` (`update_fields`), never the loaded status or hashes, so a concurrent retirement stays retired. Assignment Admin saves go through `assign_asset` (same lock order and retired re-check), write only when the file was changed, refuse retired assets in the form, and make lead/slot read-only once a row exists.
- **Resolution** (`resolution.py`). `plan_attachments` is DB-only (assignment, asset status). `combination_problem` applies `files.attachment_set_problem` (case-insensitive duplicate filenames, at most 5 files, 18 MiB total) to registered sizes, so `resolve_attachments` refuses an invalid combination before downloading; it then requires the provider's `can_download` (Drive `capabilities.canDownload`), downloads each ready asset and requires `sha256 == approved_sha256`, collecting every problem into `AttachmentHold` with `HoldCode` values `missing_assignment|unknown_asset|pending_approval|retired|inaccessible|changed_since_approval|invalid_file|invalid_combination|assignment_changed`. An optional slot with no assignment is skipped; a slot and fixed asset naming one file attach once. `recheck_resolved_attachments` is the final check: it locks the Lead, then its slot assignments, then the assets, re-plans from current state and requires the same assets with the downloaded hash still approved. **Lock order:** every transaction that locks more than one of Lead, `LeadEmailAsset` and `EmailAsset` uses Lead → assignment → asset (each in primary-key order), matching the submission transaction's Lead → Task → delivery prefix; `assign_asset`/`remove_assignments` take it through `services._lock_lead_slots` and plan their changes from the locked rows, and approve/refresh/retire lock only the asset. `tests/email_assets/test_lock_order.py` (PostgreSQL only; skipped on SQLite) proves a reassignment waits on a send's Lead lock while holding neither later lock. `check_asset_source` (review `--check-files`) performs the same download verification as a send, never trusting a checksum alone.
- **Send path.** In `gmail/tasks/follow_up.py`, only for a bound delivery and after every existing check (campaign active, stop policy, drip ownership, sent-step dedupe, usable address, due-time deferral, thread context, final stop recheck), `_resolve_delivery_attachments` resolves the step's requirements for the recipient. On `AttachmentHold`, `gmail.submission.hold_current_gmail_task_for_attachments` (Lead→Task→delivery locks; requires running, unsubmitted Task and queued delivery) requeues the same Task `ATTACHMENT_HOLD_RETRY` (60 minutes) later with `error="Attachment hold: …"` and `payload.attachment_hold_reason`; an ops `notify_degraded` alert is posted only when the reason changes. Nothing crosses the submission boundary. `stamp_submission_attempt(task, before_stamp=...)` runs `recheck_resolved_attachments` inside its Lead→Task→delivery-locked transaction before writing the boundary; an `AttachmentHold` there rolls back, the handler catches it and holds the still-unsubmitted Task the same way. Otherwise the permit fingerprint additionally covers attachment identities (filename, type, SHA-256, size), `GmailClient.send_message(attachments=…)` adds them as MIME parts after the unchanged plain-text body and submits through `media_body` (`message/rfc822`, resumable upload, 35 MB API limit) with the same `threadId`; `crm.Message.raw["attachments"]` stores per-file evidence. `stamp_submission_attempt` clears a resolved hold reason. Attachment-free sends keep the identical inline `raw` request, permit fingerprint (the key is added only when attaching), handler call and Message raw. Later steps still schedule from the actual send, so a held step delays its successors.
- **Review** (`review.py`, `review_email_attachments --campaign N [--check-files] [--problems] [--output x.json|csv]`). Read-only per Deal × attachment step: asset, filename, approved hash, delivery status and a status from the hold codes (including the per-email combination rule) plus `ready|ready_unchecked|skipped_optional|sent|sent_without_evidence|delivery_<status>|variant_undecided|unresolved_audience`; sent rows show the hash actually attached. Unenrolled Deals resolve through Lead ICP and the campaign owner.
- **One-off emails** (`one_off.py`). `resolve_one_off_attachments`, `attach_to_message`, `recheck_one_off_attachments` (the same locked recheck, immediately before `drafts.send`) and `verify_gmail_attachments` (reads a draft or sent message with `format=raw` and requires exactly the approved filename/hash set) back the `skills/gmail-oauth` drafts workflow. They never send or create Tasks.
- **Out of scope.** Legacy unbound sender-JSON Gmail, drip Gmail and LinkedIn have no file attachments. Tests: `tests/email_assets/`, `tests/gmail/test_attachment_delivery.py`, `tests/gmail/test_attachment_rollout_fixes.py` (all in the campaign QA suite).

## Campaign dashboard

Operating notes are in `docs/campaign-dashboard.md`.

A local-only page served by `campaign_dashboard/local.py` on the owner's computer, plus the Django app `email_bounces` that owns its two tables. Nothing dashboard-related is deployed to Vercel. `campaign_dashboard/` imports neither Django nor any module that does; the only project import is `linkedin.operators`. It uses raw `psycopg` with `DATABASE_URL` and writes only `email_bounces_bouncenotice` and `email_bounces_bouncescan`.

| Path | Role |
|---|---|
| `email_bounces/` | Models and migration 0001 for `BounceNotice` and `BounceScan` and a read-only Admin view. The notice's four links (Lead, delivery, message, campaign) are declared with `db_constraint=False`: plain id columns, so a scan never locks outreach rows and the migration touches no existing table |
| `campaign_dashboard/config.py` | The two mailboxes (key, addresses, operators, token variable) and limits: backfill start 2026-09-01, rescan overlap 2 days, refresh cooldown 120 s, stale scan 600 s, 400 new messages per scan, 5-minute match tolerance |
| `bounce_parser.py` | Raw notice bytes to a structured bounce (first failed recipient, kind hard or soft, reason, status code, original Message-ID); `None` for anything that is not a delivery report. Only the first 1,048,576 bytes are parsed; values are stripped of control characters and cut to their column widths |
| `gmail_api.py` | Read-only Gmail REST client: token refresh, profile, message listing, raw fetch; `GmailAuthError` on a rejected token |
| `store.py` | Raw SQL for scan records (single open scan per mailbox, cooldown, stale cleanup), notice inserts and matching |
| `scan.py` | `run_scan` for one mailbox and `scan_all` for both. Each stored notice is committed on its own; a notice the table refuses (`psycopg.DataError`) is rolled back and counted as skipped. Another database error rolls back and still closes the scan record; one mailbox failing does not stop the other |
| `board.py` | `BoardFilters` (range `7d`/`30d`/`90d`/`month`/`all`, sender, status, campaign id, ICP audience key; validated in one place, `from_query` for the router) and `build_board(conn, filters, now)`, which returns everything the page needs for one filter state in a fixed 7 statements (`QUERY_COUNT`): campaigns, ICP options, one row of facts per deal with anything since the previous period, emails sent per Toronto day, sent deliveries per channel/step/variant for the cohort (passed as arrays), the bounced action list (people whose first campaign-linked notice arrived in the range, `LIMIT 200` with a window total) and `store.last_scans`. Cohorts (the previous period observed only until the range starts, windows computed in UTC), previous-period KPIs, Toronto-day/Monday-week buckets, per-campaign/ICP/sender breakdowns and bounce reasons are aggregated in Python from the facts; every rate comes from `RATES`. ICP options are the 30 audience keys with the most people plus the selected one; an ICP filter must match `[a-z0-9][a-z0-9._:-]{0,159}`. Every count is a number of people; a notice without a campaign link, or whose Lead is gone, is not counted |
| `auth.py`, `page.py`, `http.py` | Password and signed-cookie checks, the login page and the board page (inlined once at import from `assets/board.html`, `board.css`, `board.js`; inline SVG charts drawn with `createElement`/`textContent` only, no external resources), and the request router `respond` independent of the HTTP server |
| `campaign_dashboard/local.py` | The local server (`make dashboard`, `python -m campaign_dashboard.local [--port 8787] [--env-file] [--gmail-dir]`). `build_env` takes `DATABASE_URL` from the environment or `.env` (`dotenv_values`, nothing else copied) and the client id, secret and refresh token from the existing sender token files `data/gmail/<mailbox>-token.json`, read-only; a missing or incomplete file leaves that mailbox `not_configured`, two different OAuth clients stop start-up. `LocalApp` refuses any `Host` other than `localhost:<port>` / `127.0.0.1:<port>` with 403 (DNS rebinding) and injects a cookie signed with a per-process random secret before calling `respond`, so there is no login page. A `ThreadingHTTPServer` bound to `127.0.0.1`; connections set `statement_timeout` 20 s and `lock_timeout` 1 s through the libpq `options` string |

Routes: the page, `login` (POST), `refresh` (POST with header `X-Dashboard: 1`) and `view=board&range=&sender=&status=&campaign=&icp=` (invalid values answer 400). All but login need a valid signed cookie, which the local server supplies. Refresh and the board answer `{"setup": false}` while the two tables do not exist; a database error answers 503. The page keeps its filter state in the URL fragment, so nothing about the filters reaches a server log. There is no schedule: scans run only when Refresh is pressed.

**Matching order** for a stored notice with no link yet: (1) the bounced email's RFC Message-ID equals a stored outbound Gmail `crm.Message` for the mailbox; the notice is tied to a delivery and campaign only when that message proves it (Gmail channel, same enrollment, same Lead), otherwise it links the person and message with no campaign; (2) the same Gmail thread plus a Lead with the bounced address, linked to that Lead's latest sent Gmail delivery before the notice (rules 2 and 3 allow a 5-minute clock tolerance); (3) any Lead with the bounced address and a sent Gmail delivery from the mailbox's operators before the notice, the latest one winning; (4) exactly one Lead with the address and no delivery, linked with no campaign. A row with no campaign is never counted in a campaign.

Gmail requests are read-only (`GET` only, plus the token `POST`), although the sender token files carry wider scopes. The token files are never written, and Google credentials never leave the machine. Logs and error fields carry counts and exception class names only. Tests: `tests/email_bounces/`, `tests/campaign_dashboard/`, and the PostgreSQL suite `scripts/qa_campaigns.py --suite dashboard`.

## Standalone Invitation Withdrawal

`manage.py withdraw_invitations --account primary|backfill [--since YYYY-MM-DD] --before YYYY-MM-DD [--limit N] [--apply]` is intentionally outside the Task queue and daemon. `--since` is an optional inclusive midnight boundary and `--before` is an exclusive boundary in `ACTIVE_TIMEZONE`; omitting `--limit` attempts every visible LinkedIn Sent Invitation in the approximate date window, while providing it caps confirmed withdrawals, not CRM candidates processed. Default no-apply mode remains a DB-only attribution report: it prints the account/operator, evidence counts, exclusions, selected date range, CRM scan pool, and withdrawal target. Apply mode is LinkedIn-date driven and is not limited to that CRM pool, so a zero-candidate CRM pre-plan does not skip the authenticated live scan; at normal verbosity it omits the full CRM candidate row dump so long live runs stay observable, while `-v 2` restores the debug list. `--apply` acquires a same-sender PostgreSQL advisory lock on a dedicated connection, rejects a fresh `DaemonHeartbeat` or persistent Chromium `Singleton*` marker, then opens `StandaloneLinkedInSession` and verifies Voyager's self-profile resolves to the requested operator.

CRM reconciliation is account-wide and requires positive OpenOutreach attribution. Current rows need `invitation_sent_at` plus same-operator `invitation_sender`. Legacy pre-plan rows need a nonblank `sent_note` and exactly one CONNECT `ActionLog` for the selected `LinkedInProfile` and same Campaign written from 0 through 10 seconds after the Deal's PENDING `update_date`; a log that can match two Deals is ambiguous and excludes both from the pre-plan. PENDING alone, partial ledgers, other senders, missing public IDs, and multiple proven Deals for one LinkedIn profile do not prevent date-only LinkedIn cleanup. Before any click, `actions/invitations.py` opens `/mynetwork/invitation-manager/sent/` and gradually scrolls the actual `<main>` container with randomized ordinary mouse-wheel increments and pauses. It scans live sent-invitation cards by visible `Sent N days/weeks/months ago` labels until it reaches a genuinely stagnant list end, hits the two-hour time cap, satisfies `--limit`, or passes the optional `--since` boundary; LinkedIn's displayed People total is not trusted as a completion boundary because it can underreport loaded invitation history. There is no hard scroll-round cap; rounds remain telemetry. Each scroll round extracts all loaded card profile URLs, Withdraw aria labels, and sent-age labels in one browser-side pass so runtime scales with LinkedIn loading rather than per-card Playwright calls. The visible labels are approximate and intentionally tolerated because LinkedIn coarsens month labels. The click is scoped to each date-eligible card's own Withdraw control; the confirmation must expose one unambiguous Withdraw control, and that exact card must disappear before success is recorded. Every confirmed click writes `InvitationWithdrawalRecord` with public ID, visible name, visible label, source, and optional Deal link. A live card under the verified sender plus an exact public-ID match to one PENDING Deal owned by that sender's Campaign is authoritative legacy attribution even when the DB pre-plan was empty: the command links the record, stamps `invitation_sender` and `invitation_withdrawn_at`, marks the Deal FAILED/Failed without fabricating an exact `invitation_sent_at`, and writes one `ActionLog.WITHDRAW_INVITE`. Proven pre-plan candidates retain their stricter ledger validation. The post-click write retries once on a dead DB connection, and the same operator's automatic connect lane rejects any Lead with confirmed CRM withdrawal history.

## Qualification ML Pipeline

Long withdrawal batches retry exact-card lookup when a LinkedIn reload transiently destroys Playwright's execution context. Cleanup also tolerates a leftover confirmation dialog detaching itself during cancellation; the following exact-card lookup remains authoritative.

GPR (sklearn, ConstantKernel * RBF) inside Pipeline(StandardScaler, GPR) with BALD active learning:

1. **Balance-driven selection** — n_negatives > n_positives → exploit (highest P); otherwise → explore (highest BALD).
2. **LLM decision** — All decisions via LLM (`qualify_lead.j2`). GP only for candidate selection and confidence gate.
3. **READY_TO_CONNECT gate** — P(f > 0.5) above `min_ready_to_connect_prob` (0.9) promotes QUALIFIED → READY_TO_CONNECT.

384-dim FastEmbed embeddings stored directly on Lead model, per-campaign GP models at ``Campaign.model_blob` (BinaryField)`. Cold start returns None until >=2 labels of both classes.

## Django Apps

Project apps in `INSTALLED_APPS` (plus `drip`, described above):

- **`linkedin`** — Main app: Campaign (owned by one User), LinkedInProfile, SearchKeyword, ActionLog, Task, LinkedInDiscoveryLead, and LinkedIn feed collection job/post/observation models. All automation logic.
- **`crm`** — durable contacts/messages/meetings plus the canonical sales domain (`SalesOwner`, `Account`, `Opportunity`, contacts, Actions, stage events, and Sheet baselines). Legacy `Deal` remains outreach automation state and defines `ClosingReason`.
- **`chat`** — `ChatMessage` model (GenericForeignKey to any object, content, owner, answer_to threading, topic).
- **`email_assets`** — `EmailAsset` and `LeadEmailAsset`: reusable approved email attachments (see Email Attachments).

## CRM Data Model

- **Campaign** (`linkedin/models.py`) — `name` (unique), `user` (FK to User), `product_docs`, `campaign_objective`, `booking_link`, `is_freemium`, `action_fraction`, `seed_public_ids` (JSONField).
- **LinkedInProfile** (`linkedin/models.py`) — 1:1 with User. Credentials and outbound rate limits (`connect_daily_limit`, `connect_weekly_limit`, `follow_up_daily_limit`). Discovery volume is configured globally through `DISCOVERY_DAILY_LIMIT`, not per profile. Methods: `can_execute`/`rate_limit_reasons`/`record_action`/`mark_exhausted`. In-memory `_exhausted` dict records LinkedIn-reported daily exhaustion separately from DB-enforced daily/weekly/global caps.
- **SearchKeyword** (`linkedin/models.py`) — FK to Campaign. `keyword`, `used`, `used_at`. Unique on `(campaign, keyword)`.
- **ActionLog** (`linkedin/models.py`) — FK to LinkedInProfile + Campaign. `action_type` (connect/follow_up/withdraw_invite), `created_at`. Composite index on `(linkedin_profile, action_type, created_at)`.
- **Lead** (`crm/models/lead.py`) — Per LinkedIn URL (`linkedin_url` = unique). `public_identifier` (derived from URL). `first_name`, `last_name`, `company_name`. `description` = parsed profile JSON. `embedding` = 384-dim float32 BinaryField (nullable). `disqualified` = permanent exclusion. `embedding_array` property for numpy access. `get_labeled_arrays(campaign)` classmethod returns (X, y) for GP warm start. Labels: non-FAILED state → 1, FAILED+DISQUALIFIED → 0, other FAILED → skipped.
- **Deal** (`crm/models/deal.py`) — Per campaign (campaign-scoped via FK). `state` = CharField (ProfileState choices). `closing_reason` = CharField (ClosingReason choices: COMPLETED/FAILED/DISQUALIFIED). `reason` = qualification/failure reason. `invitation_sent_at`, `invitation_sender`, and `invitation_withdrawn_at` form the positive project-send/withdrawal ledger; PENDING state alone is never evidence that OpenOutreach sent the invitation. `connect_attempts` = retry count. `backoff_hours` = check_pending backoff. `creation_date`, `update_date`.
- **Account / Opportunity** (`crm/models/sales.py`) — stable UUID-backed account sales motions, separate from Deal. Opportunity owns the explicit sender, canonical stage and stage-entered time, sales-motion step, last meaningful activity, manual pin, value/probability, and won/lost outcome. CRM v2 also persists whether it is an Active Account, the deterministic admission reason/reason set and evidence tier, evaluation time, and reversible inactive metadata. Weak automated rows are deactivated rather than deleted or closed; human sales fields remain authoritative.
- **OpportunityContact / OpportunityAction** (`crm/models/sales.py`) — many stable Lead relationships per Opportunity with champion/decision-maker/stakeholder roles, plus durable owner/target/due/waiting/draft/disposition/handled state for the next work item. Names are display values only.
- **OpportunityStageEvent / OpportunitySheetState** (`crm/models/sales.py`) — stage audit history and per-human-field Sheet baselines used for conservative three-way merge conflict detection.
- **Task** (`linkedin/models.py`) — `task_type` (`Task.TaskType` choices; `Task.save()` skips task-type choice validation so deploy-skew rows can still be marked failed), `status` (pending/running/completed/failed), `scheduled_at`, `payload` (JSONField), `error`, `started_at`, `completed_at`. Composite index on `(status, scheduled_at)`. Pending/running `sweep_connections` and `discovery` rows require `payload.operator`; discovery payloads carry the `mynetwork_recommendations` source, section/scroll counters, per-run seen identities, and a bounded profile queue. Startup reconciliation replaces pending search-era payloads with fresh recommendation state. Migration `0022` fails pending/running legacy `withdraw_invites` rows before removing that task choice; migration `0023` adds discovery.
- **LinkedInDiscoveryLead** (`linkedin/models.py`) — separate non-CRM collection table, globally unique by canonical public identifier and profile URL. Stores parsed Voyager profile data plus the first storing operator/account, one potential ICP, and collection timestamps. Rows never become outbound-eligible through this model.
- **LinkedInFeedCollectionJob / LinkedInFeedPost / LinkedInFeedObservation** (`linkedin/models.py`) — feed collector ledger. Jobs are one per sender/day and carry retry/completion state. Posts are canonical activity/text records. Observations record which sender account saw each post and how often.
- **FedRAMPMarketplaceSourceState / FedRAMPMarketplaceSignal** (`linkedin/models.py`) — durable official-marketplace baseline and review ledger. Source states retain changelog IDs and compact product snapshots. Signals use a unique canonical transition key and retain Codex decisions plus `slack_notified_at`, making collection and notification idempotent across machines that share the database.
- **ChatMessage** (`chat/models.py`) — GenericForeignKey to any object. `content`, `owner`, `answer_to` (self FK), `topic` (self FK), `recipients`, `to` (M2M to User).

## Key Modules

`scripts/qa_campaigns.py --suite accepted-connections` runs the reporting,
CRM-refresh, People, scheduler-wrapper, evidence, and lock regressions with the
existing disposable PostgreSQL/blocked-external-I/O harness. Default `campaigns`
still runs the full campaign suite. Receipts identify the selected suite; a
focused reporting pass does not claim campaign render coverage.

- **`accepted_connections.py` / `notifications/accepted_connections_sheet.py`** — retired standalone Deal/Message reporting projection. `refresh_crm_v2` and the scheduled wrapper never invoke it, and the normal CRM workbook no longer contains `Accepted — Awaiting Reply`. `sync_accepted_connections` remains only for an explicitly requested historical one-off; it is not a workflow dependency and does not affect runtime eligibility, Tasks, or sending behavior.
- **`linkedin_pending.py` / `notifications/linkedin_pending_sheet.py`** — scheduled read-only projection of actionable LinkedIn inbound stored in `crm.Message` during the last 14 days. It requires an exact nonblank thread plus one unambiguous canonical owner from that conversation, excludes automation, declines, acknowledgment-only text, and non-actionable statements, and models the thread sequentially so a later human outbound clears pending work while a later actionable inbound reopens the same stable UUID5 row. The Sheet publisher owns `LinkedIn Pending`, keeps visible received/owner/person/company/profile/message/age columns plus hidden stable IDs, and incrementally deletes stale/resolved rows, updates retained rows, appends new rows, and moves existing rows into oldest-first urgency order without rebuilding the tab. Conditional formatting bands the full visible row and emphasizes the age cell in three cohorts: red for 7+ days, amber for 3-6 days, and cool blue for 0-2 days. It never calls LinkedIn, creates Tasks, changes CRM/outreach state, or sends.

- **`campaign_integrations.py` / `campaign_callbacks.py`** — opt-in external enrollment into an exact existing campaign/version/audience (`CampaignSubmission` receipt per `(source, reference_id)`) and its completion notices, which only read normal campaign receipts: `sent` (this sender's invitation receipt, or the frozen note marked sent), `uncertain` (connection delivery `unclear`), `failed` (Deal failed/closed) or `held` (`already_connected`, `pending_invitation_exists`, `delivery_stopped`). When the pre-send profile check in `tasks/connect.py` finds the person already connected or with a pending invitation, `message_delivery_runtime.close_unsent_connection_delivery` closes the never-sent frozen note in the same transaction as the Deal state (`stopped`, or `unclear` if an earlier attempt took it into sending). `campaign_callbacks.reconcile` runs the same close as recovery for a note left open by a check interrupted before that commit; it writes only that receipt. The connect lane never invites a version-bound Deal again once its note is `sending`/`sent`/`unclear` (`_hold_attempted_connection`: `sending` becomes `unclear`, the Deal moves to Pending), whatever the profile shows; `failed` notes keep their existing retry. `_hold_attempted_connections` settles those Deals at the start of each connect pass, before the rate-limit check. `actions/connect.InviteAttempt` calls back immediately before the first Connect or Send click, where a bound attempt marks `sending` and reserves its `connect` ActionLog in one transaction (`record_action` returns the row); `may_have_sent` is cleared only when `_unsent_invite_proven` sees an invite route/dialog with its controls or the email prompt and no Pending control; `ExistingPendingInvite` after any click keeps the reservation as `unclear`. Non-success ends keep the reservation and mark `unclear` only when a send may have happened; otherwise they mark `failed`/`stopped` and delete the reservation, so pre-click failures stay retryable. A completed send is not logged again. Follow-up and pacing behavior are unchanged. Submit accepts an optional `message_version_hash` exact-copy precondition (omitted from the reference digest when absent); a pre-check reference replayed with its frozen version's hash and otherwise identical input matches its original receipt. Events are delivered by the signed HTTPS worker or exported/acknowledged through `campaign_enrollments outcomes|ack-outcomes`.
- **`daemon.py`** — Worker loop with outbound scheduling plus sender-aware discovery gating, `_build_qualifiers()`, `heal_tasks()`, freemium import, `_FreemiumRotator`. Weekday claims exclude discovery until the sender completes connection work; once the actual connectable pool is empty, discovery wins over synthetic pacing catch-up from self-rescheduling connect tasks. Rest-day discovery is unrestricted, while manual replies/status summaries retain priority.
- **`discovery/config.py`** — strict discovery setting validation, local-day boundaries, actual-pool-aware weekday connection-completion checks, and unrestricted rest-day gating. Empty connect-task retries are queue-healing state, not unfinished connection work, so they cannot block discovery.
- **`discovery/sources/mynetwork_recommendations.py`** — section-rooted `/mynetwork/grow/` extraction for `Suggestions for you` and dynamic `People you may know...` blocks, including exact section-scoped Show All overlays and bounded scrolling.
- **`discovery/sources/profile_recommendations.py`** — optional depth-1 extraction from a visited profile's `More profiles for you` rail and exact browse-map overlay; depth-1 profiles never expand recursively.
- **`discovery/sources/recommendation_common.py`** — canonical profile-anchor extraction, source metadata, bounded overlay scrolling, authentication checks, and exact overlay dismissal shared by the two read-only sources.
- **`discovery/screening.py`** — low-temperature structured batch scorer against the current sender's enabled discovery ICP descriptions. The model returns one best ICP plus a 0-100 fit score per card; code applies `DISCOVERY_VISIT_SCORE_THRESHOLD`, canonicalizes returned profile IDs before strict unknown/duplicate validation, and still rejects invented ICP names. Malformed screening batches are skipped fail-closed by the collector rather than visited.
- **`discovery/collector.py`** — deterministic CRM/discovery/suppression skips, atomic env-configured per-sender daily-cap enforcement, Voyager profile persistence, bounded task cursor/counters, next-day rollover, and sender-scoped startup task reconciliation.
- **`tasks/discovery.py`** — daemon handler entrypoint for one bounded discovery unit.
- **`management/commands/start_discovery.py`** — dry-run configuration/capacity/eligibility inspection and explicit task enqueue.
- **`management/commands/run_discovery_once.py`** — controlled live runner that keeps one selected browser profile open for up to `--max-tasks` sender-scoped discovery Tasks (default one), including their short continuation delays, and exits without claiming any other queue lane.
- **`management/commands/probe_discovery_recommendations.py`** — read-only saved-session selector probe. It fails closed on a fresh daemon/browser owner, verifies the authenticated identity, My Network sections/Show All, and one profile browse-map overlay, then writes only a sanitized local artifact.
- **`feed_collection.py`** — Daily LinkedIn home-feed collector helpers: sender/day job scheduling, CDP page collection, DOM extraction, canonical post upsert, and per-sender observation dedupe.
- **`marketplace_listener.py`** — Fetches and schema-validates the official FedRAMP changelog and full snapshot, detects new legacy Ready and Program-path Initial Implementation transitions, deduplicates the two source paths, and persists source baselines and target signals transactionally.
- **`granola.py`** — Read-only Granola API client. Bearer-authenticated note listing, exact-note retrieval, schema checks, and complete cursor-paginated transcripts; all transport/auth/shape failures become `GranolaError` without exposing the key.
- **`marketplace_analysis.py`** — Serializes unreviewed marketplace signals with CRM matches for Codex, validates Codex decisions, gates high-signal alerts, groups offerings by provider, and records Slack notification completion.
- **`management/commands/collect_linkedin_feed.py`** — Short-lived collector child command spawned by `daemon_supervisor.py`; connects to the daemon browser over CDP and stores feed posts.
- **`diagnostics.py`** — `failure_diagnostics()` context manager, `capture_failure()` saves page HTML/screenshot/traceback to `/tmp/openoutreach-diagnostics/`.
- **`tasks/connect.py`** — `handle_connect`, `ConnectStrategy`, `enqueue_connect`/`enqueue_follow_up`. Connect-note rendering uses `icp_outbound.safe_company_name()` so `"Unknown Company"` never leaks into outbound notes.
- **`actions/invitations.py`** — Human-paced Sent Invitations manager scanners, visible sent-age parsing, exact profile-card/name matching helper, URL-only date cleanup withdrawal, scoped Withdraw dialog confirmation, and post-click card-disappearance verification.
- **`invitation_withdrawal.py`** — Account-wide positive-evidence planning for CRM reconciliation, optional bounded date window, unique legacy connect-log matching, daemon/browser conflict checks, dedicated Postgres sender lock, date-based Sent-card batch execution, and withdrawal ledger persistence.
- **`management/commands/withdraw_invitations.py`** — Required account/date command interface, DB-only dry-run report, explicit `--apply`, credential-slot resolution, and authenticated LinkedIn identity verification.
- **`tasks/sweep_connections.py`** — `handle_sweep_connections`, `enqueue_sweep_connections`, shared `reconcile_pending_connections` and `process_accepted_deal`. Replaces legacy `check_pending`.
  Its pre-browser Pending ledger is deliberately a narrow values projection; it does not hydrate Campaign or Lead objects. Only LinkedIn-matched Deal IDs are hydrated afterward, with `Campaign.model_blob`, campaign documents/seeds, and `Lead.embedding` deferred. This prevents inactive campaigns with large trained models from multiplying those blobs across every Pending row and blocking the sender daemon before Playwright starts.
- **`tasks/follow_up.py`** — `handle_follow_up`, rigid ICP LinkedIn DM send routed through frozen `payload.icp` or legacy `resolve_icp`, sequence payload shim, rate limiting, and the strict optional-media branch with a post-upload final stop guard and no retry after an unclear submission.
- **`tasks/follow_up_submission.py`** — durable current-media submit marker, exact `crm.Message` evidence lookup, and uncertainty-aware stale Task recovery.
- **`tasks/manual_reply.py`** — `handle_manual_reply`, Slack-composed LinkedIn reply sends from the daemon's logged-in browser account. It refuses a `thread_external_id` whose recorded owners (`db/messages.linkedin_thread_owners`: outbound sales owners/senders and inbound `raw["received_by"]`) are not exactly this sender.
- **`pipeline/qualify.py`** — `run_qualification()`, `fetch_qualification_candidates()`.
- **`pipeline/search.py`** — `run_search()`, keyword management.
- **`pipeline/search_keywords.py`** — `generate_search_keywords()` via LLM.
- **`pipeline/ready_pool.py`** — GP confidence gate, `promote_to_ready()`.
- **`pipeline/pools.py`** — Composable generators: `search_source` → `qualify_source` → `ready_source`.
- **`pipeline/freemium_pool.py`** — Seed priority + undiscovered pool, ranked by qualifier.
- **`lead_analysis.py`** — Offline Codex lead review queue/apply helper. Serializes leads awaiting qualification with profile and campaign context, validates Codex decision JSON, and applies decisions as campaign-scoped Deals without calling an LLM.
- **`followup_analysis.py`** — legacy lead/name-based Codex queue/apply helper used only by explicit `generate_followups --legacy`. It can write the former operator-tab shape without sending; canonical draft export/apply lives in `crm_followup_analysis.py` and `canonical_followup_command.py`.
- **`ml/qualifier.py`** — `Qualifier` protocol, `BayesianQualifier`, `KitQualifier`, `qualify_with_llm()`.
- **`ml/embeddings.py`** — FastEmbed utilities, `embed_profile()`.
- **`ml/profile_text.py`** — `build_profile_text()`.
- **`ml/hub.py`** — HuggingFace kit loader (`fetch_kit()`).
- **`browser/session.py`** — `AccountSession`: handle, linkedin_profile, page, context, browser, playwright. `campaigns` property (via Campaign.user FK). `ensure_browser()` launches/recovers browser. Cookie expiry check via `_maybe_refresh_cookies()`.
- **`browser/registry.py`** — `AccountSessionRegistry`, `get_or_create_session()`.
- **`browser/login.py`** — `start_browser_session()` — browser launch + LinkedIn login.
- **`browser/nav.py`** — Navigation helpers and `goto_page()`; profile discovery does not globally harvest profile links.
- **`db/leads.py`** — Lead CRUD, `lead_to_profile_dict()`, `get_leads_for_qualification()`, `disqualify_lead()`.
- **`db/deals.py`** — Deal/state ops, `set_profile_state()`, `increment_connect_attempts()`, `create_freemium_deal()`.
- **`db/enrichment.py`** — Lazy enrichment/embedding (`ensure_profile_embedded()`).
- **`db/chat.py`** — `save_chat_message()`; confirmed current media sends pass their validated attachment identity into `crm.Message.raw` without making persistence failure unwind an already-completed LinkedIn send.
- **`db/urls.py`** — `url_to_public_id()`, `public_id_to_url()` — LinkedIn URL ↔ public identifier conversion.
- **`db/messages.py`** — `persist_thread()`: idempotent get_or_create per `(source, external_id)`; derives LinkedIn direction from a normalized sender match against the Lead name, stripping common honorifics like `Dr.` while explicit daemon operator senders still force outbound. LinkedIn outbound echoes that arrive with the lead as sender are also forced outbound when they match stored `sent_note` text, a narrow legacy connect-note pattern, or a self-addressed opener such as `Hey <lead given-name token>,`; the token form handles stored middle initials and extra given names. Falls back to `now()` on malformed timestamps. Called from `actions/conversations.py:get_conversation` as a best-effort side effect — never breaks the caller.
- **`gmail/data_sync.py`** — Direct Gmail relationship/context helpers. Every exact email-bearing Lead is considered independently of legacy Deal state and `Lead.disqualified`; those remain send-suppression concerns. Exact identities are searched in batches of at most 40. A 500-hit truncated OR query is recursively split for fairness; a single noisy address is bounded at 2,000 hits and reported as capped. At most 80 unique threads are fetched per mailbox/run, with deferred/checkpoint telemetry for convergent follow-up runs. Drafts, scheduled mail, machine replies and list mail are excluded, full threads are date-clipped, group messages map per exact RFC participant, Send-As aliases resolve outbound ownership, and mailbox-local Gmail IDs are namespaced before `crm.Message` persistence. A separate metadata-only, newest-first 90-day scan inspects at most 500 message hits / 500 candidate threads and returns exact bidirectional external participants (including account provenance) that have no Lead; it never creates Leads or outbound work. Gmail-delivered Gemini/Meet notes persist into `crm.Meeting.gemini_notes_raw` with conservative title/date/lead matching.
- **`conf.py`** — Config loading (dotenv), `CAMPAIGN_CONFIG`, path constants, `get_first_active_profile_handle()`.
- **`exceptions.py`** — core typed failures including LinkedIn media validation/mismatch and submission-unclear errors; the latter prevents automatic retry after a media Send click may have reached LinkedIn.
- **`onboarding.py`** — Interactive setup.
- **`agents/follow_up.py`** — ReAct agent for follow-up conversations. Tools: `read_conversation`, `send_message`, `mark_completed`, `schedule_follow_up`.
- **`message_media.py`** — approved-root resolver and immutable media identity for one GIF/MP4 attachment: path containment, signature, 20 MiB, MIME, size, and SHA-256 validation plus frozen-metadata drift checks.
- **`actions/`** — `connect.py` (`send_connection_request`; invite-note UI also recognizes LinkedIn's current `We know each other` textarea placeholder), `status.py` (`get_connection_status`), `message.py` (`send_raw_message` plus exact-URN `send_direct_message_once` with optional attachment readiness polling and one-click outcome classification), `profile.py` (profile extraction), `search.py` (LinkedIn search), `conversations.py` (`get_conversation`).
- **`notifications/active_account_people.py`** — canonical People projection. It reads manual Active Accounts as the exact company/account boundary, then admits only contacts backed by human inbound Gmail, calendar/Granola participation, an exact Main point of contact name, or a deliberately curated primary/champion/decision-maker/nonblank-notes OpportunityContact. Exact company-name matches and blank automatic stakeholder links alone do not qualify. Company display comes from the canonical account. Within one account, exact normalized-name duplicates merge only when they have at most one nonblank LinkedIn identity and one nonblank email identity, so complementary email-first and LinkedIn-first records produce one row without collapsing conflicting people. Company cohorts sort by their newest Gmail or past meeting contact; future calendar events are excluded from recency. People within each cohort sort by manual Priority, explicit opportunity contact role, reviewed role/title seniority, and individual Gmail/past-meeting recency. The publisher adds alternating cohort bands and top dividers without blank rows or merges, preserving normal filtering. It derives stored contact/profile/sync fields, preserves Notes/Priority/unknown columns by canonical LinkedIn URL or unique email, omits AI Notes, Lead ID, Outreach status, and Stage, and publishes through backup, staging readback, source fingerprint checks, atomic title swap, and final readback. `--reset` intentionally discards the old rows. No fuzzy account matching, DB writes, LLM work, or sends occur.
  People skips Active Accounts rows whose Company conflicts with the resolved Account ID before using either field or the main-contact names. Preview and publication JSON both report the aggregate `skipped_company_account_id_mismatch` count.
- **`notifications/sheets.py`** — legacy all-Leads People exporter retained only for deliberate historical diagnostics and never scheduled.
- **`notifications/crm_sheets.py`** — shared safe Sheet primitives plus retired-surface adapters used only for exact first-cutover import, inventory, backup, and recovery. Legacy Opportunities, Pipeline, Recovery, and sender Followups are not canonical publication targets after v2 activation. New plan rows use native `appendCells` after the last populated row so gaps cannot overwrite later stable IDs or operator cells. Staged readback semantically normalizes only declared human-owned fields while keeping stable identities, system values, and baselines exact.
- **Manual Active Accounts + generated Actions/People (`notifications/manual_active_accounts.py`, `crm_v2_publish.py`, `notifications/crm_v2_sheets.py`)** — `Active Accounts` is an operator-owned Attio-style ledger with Company, Owner, Stage, Main point of contact, Next step, Next step due, Notes, and hidden Opportunity/Account IDs. The daily workflow never creates, clears, reorders, replaces, formats, or otherwise writes it. Bound rows may feed only Owner and Stage to the database by exact Opportunity ID, and those same exact Opportunity IDs are the inclusion boundary for Actions. Generated work outside that scope is cancelled; human-authored database tasks outside it are preserved but omitted from the generated tab. Unbound rows cannot authorize Actions. `Actions` retains stable-ID three-way merge/readback semantics; People derives its account scope from validated Active Accounts rows and filters its contacts by relationship evidence. Pipeline and Recovery remain retired.
- **CRM v2 DB reconciliation (`crm_v2_reconcile.py`)** — the transactional write bridge from resolved account evidence to durable Account/primary Opportunity/contact state. Dry-run executes the apply path under rollback. Exact Opportunity/Lead links win; unanchored account domain/name ambiguity fails closed. Only admitted evidence creates rows, exact disqualified Leads remain linkable contacts, blank domains are filled only from one unique business domain, and stale bootstrap/system Opportunities are reversibly deactivated. Manual/Sheet Opportunities and pins are authoritative. The service never creates Actions or changes owner, stage, sales-motion step, value, or probability.
- **Canonical CRM domain** — `crm.SalesOwner`, `Account`, `Opportunity`, `OpportunityContact`, `OpportunityAction`, `OpportunityStageEvent`, and `OpportunitySheetState` are UUID-backed durable sales state. Legacy `Deal` remains outreach automation state. `MeetingParticipant` and `MeetingNote` add multi-contact and Granola/Gemini context while legacy Meeting fields remain for additive rollout. `Message.operator` stores strict sender provenance when known.
- **CRM v2 admission/action policy** — `crm_v2_policy.py`, `crm_v2_evidence.py`, and `crm_v2_actions.py` admit accounts from explicit human/Sales Motion state, real meetings, human Gmail, or substantive bidirectional LinkedIn evidence in that order. One-sided outbound remains contact-only in Postgres. Automated Actions are narrower than admission: real calendar meetings, deterministic high-intent Gmail replies/threads, and explicit owner-assigned next-step bullets in complete matched `MeetingNote` rows linked to the exact Opportunity can create or refresh them, and only for Opportunities whose exact hidden IDs are present in Active Accounts. Note selection uses recording time across Granola and Gemini, with Granola winning only same-time ties; the note UUID becomes Action provenance, unrelated outbound email cannot resolve it, and an explicitly completed/handled note-keyed Action does. LinkedIn is retained as stored/admission context but is never considered for Action reminders or provenance; low-intent human Gmail may admit an account without creating work. Existing explicit human actions remain authoritative in the database but are not published outside the Active Accounts scope. At most one replaceable current action is generated per opportunity; exact Gmail-thread direction decides `Needs response` versus `Waiting`, and missing owner/target fails closed except for an exactly linked account-level meeting-note commitment. Actions serialize in `Why now` urgency order before due date; `crm_v2_actions_layout.py` moves full stable-ID rows into that order and adds urgency cohort bands, cohort-start dividers, and due-today/overdue emphasis to the staged sheet before readback. Database suppression such as `Lead.disqualified` remains valid; legacy People `Don't send` cells are ignored. `sync_crm_v2_context --apply` writes database context only, and canonical CRM/drafting paths never read or write People.
- **Explicit Actions replacement** — Normal routine publication reads the exact bound Opportunity scope plus Owner/Stage edits from manual `Active Accounts`, preserves the Actions three-way human-edit import inside that scope, and fails closed on invalid edits. The operator-authorized `refresh_crm_v2 --apply --routine --replace-sheet-state` path skips only current Actions imports, reports that discarded count, and rebuilds only the in-scope Actions through the full private backup, staged readback, atomic title swap, baseline commit, and archive cleanup. `Active Accounts` and `People` are never written by this option.
- **Legacy Followup generator** — the former lead/name-based sheet rebuild is retained only behind explicit `generate_followups --legacy` for deliberate recovery. Canonical drafting consumes persisted Actions and publication uses `refresh_crm_v2 --apply --routine`.
- **`docs/followups-sort-buttons.gs`** — Google Apps Script (paste into the spreadsheet's Extensions → Apps Script). Adds a "Followups" menu with two within-section sort actions on any `<Operator> - Followups` tab: "Sort: Action needed" (both Sent toggles = No first, then PRIORITY desc) and "Sort: Days since (oldest first)". Reads formulas alongside values so HYPERLINK cells survive the sort; writes each section's data rows back as one range so divider merges stay intact. Column order depends on `FU_HEADERS` in `notifications/sheets.py`.
- **Sales Motion account tracker skill (`skills/boundera-sales-motion/`)** — a repo-portable, non-secret Codex skill and deterministic native-tab clone/verifier for the separate Sales Motion workbook. The live `Template` tab remains authoritative; the helper uses `secrets/sheets-service-account.json` at runtime and preserves merges, dimensions, dropdowns, and conditional formats. `docs/sales-motion-summary.md`, `docs/sales-motion-framework.md`, and `docs/sales-motion-video-transcript.md` provide the concise, exact-task, and timestamped source layers respectively. Next-call blocks contain only a one-line Confirm context after spoken introductions, then bold `1. SHORT TOPIC TITLE — “Spoken question?”` lines, scenario bullets indented with two em spaces (bold labels, regular follow-ups), and regular `Listen →` notes indented with three em spaces; separate groups with blank lines and omit setup/how-to/intro scripts, pacing and preparation sections. Apply this default when creating or revising a call block; it does not authorize changes to other account tabs. Keep logistics and preparation in account context/task details, and preserve native geometry.
- **Boundera copy skills (`skills/boundera-sales/`, `skills/boundera-icp-messages/`)** — `boundera-sales` is intentionally limited to one-off email, LinkedIn, SMS/Slack, recap, scheduling, and objection copy outside the structured campaign Sheet. `boundera-icp-messages` exclusively authors or reviews the eight visible sequence columns in the shared `General ICP Messages` draft. It reads the live General draft and latest explicitly imported shared JSON when available. The Sheet skill never imports JSON, creates Tasks, activates a Campaign, or treats a Sheet edit as deployed copy without a separate user request.
- **Legacy sender-tab transition boundary** — Both JSON files use the v2 `shared_programs`/`sender_icps` envelope. The hidden sender-specific tabs and `CSP_ROLE_PERSONA_AUTHORING_BUCKETS` remain only for unbound-campaign transition and rollback. `sync_icp_messages` operates a requested sender-specific surface and `sender_icps`; it never reads the General tab or changes `shared_programs`. Bound Deals resolve the explicit General audience and immutable version created from imported shared JSON.
- **Explicit Marketplace lead classification** — The one-time reviewed assignment workflow under ignored `artifacts/leads/icp-classification-2026-09-08/` joins exact LinkedIn identities to operator-reviewed ICP audience keys and canonical role tags. Its source snapshot, review plan, and receipts support exact readback; unresolved or excluded profiles are held. It changes only `Lead.icp`/`Lead.role_tag` on existing records and creates missing Lead identities without Deals or Tasks. Existing active-campaign dependencies or frozen enrollments block the import. Marketplace lead-sheet J `Role Tag` retains its strict canonical dropdown, while K `ICP` shows the corresponding readable shared-program label. Sheet cell writes are scoped and source-checked, with native metadata and value readback. This is a manual classification import, not a scheduled sync, runtime audience inference, message-copy edit, or campaign activation. Production rendering still uses the separately imported JSON and version/enrollment boundaries above.
- **Sales calendar links (`linkedin/calendar_links.py`)** — canonical Arian Cal.com URLs for first-time introductions, established-opportunity next steps, technical/product deep dives, general calls, and quick chats. Sales drafting should select from the named constants instead of embedding remembered URLs.
- **`notifications/synthesis.py`** — retained legacy/manual helper only. The People publisher no longer invokes it, so publication cannot make sales decisions or mutate Lead/Deal synthesis state.
- **`api/client.py`** — `PlaywrightLinkedinAPI`: browser-context fetch (runs JS `fetch()` inside Playwright page for authentic headers). `get_profile()` with tenacity retry.
- **`api/voyager.py`** — `LinkedInProfile` dataclass (url, urn, full_name, headline, positions, educations, country_code, supported_locales, connection_distance/degree). `parse_linkedin_voyager_response()`.
- **`api/newsletter.py`** — `subscribe_to_newsletter()` via Brevo form, `ensure_newsletter_subscription()`.
- **`api/messaging/send.py`** — Send messages via Voyager messaging API.
- **`api/messaging/conversations.py`** — Fetch conversations/messages.
- **`api/messaging/utils.py`** — Shared helpers: `get_self_urn()`, `encode_urn()`, `check_response()`.
- **`setup/freemium.py`** — `import_freemium_campaign()`, `seed_profiles()`.
- **`setup/gdpr.py`** — `apply_gdpr_newsletter_override()`.
- **`setup/self_profile.py`** — `ensure_self_profile()`.
- **`setup/seeds.py`** — User-provided seed profiles: parse URLs and create Leads + QUALIFIED Deals.
- **`management/commands/discover_inbox_leads.py`** — Standalone LinkedIn Messaging inbox lead discovery. Uses the same env-backed `StandaloneLinkedInSession` account slots as message backfill (`LINKEDIN_USERNAME`/`LINKEDIN_PASSWORD` and `BACKFILL_LINKEDIN_USERNAME`/`BACKFILL_LINKEDIN_PASSWORD`). After login it opens the visible browser to `/messaging/`, then crawls Voyager messaging conversations from that authenticated browser context. The first batch uses LinkedIn's recent-conversation query; older pages use the same `lastUpdatedBefore` / `nextCursor` category query emitted by scrolling the conversation list in the UI, stopping at the 90-day default window or `--max-pages`. It skips existing leads by canonical LinkedIn URL, `Lead.public_identifier`, stored profile URN, or existing `crm.Message.thread_external_id`, and classifies non-duplicate 1:1 threads with the Boundera FedRAMP/CMMC `inbox_lead_relevance.j2` prompt. Campaign objective/docs are deliberately ignored for relevance; `--campaign` only chooses the destination Deal campaign. Full Voyager profile enrichment is preferred; when LinkedIn returns private/restricted 403s, the command falls back to the inbox participant payload (name, headline, profile URL / `fsd_profile` URN). Default mode is dry-run; `--apply` creates `Lead` + `Deal(state=CONNECTED)` rows, stamps canonical `Lead.icp` (`CSPs`, `3PAOs/Assessors`, `Advisors`, `Channel`, `CMMC Buyers`, `CMMC Advisor/Channel`), stores the LinkedIn thread through `persist_thread`, and stamps `Deal.last_reply_at` from newest inbound. It does not enqueue `Task` rows.
- **`management/commands/sync_gmail_context.py`** — Direct Gmail relationship/context command. `--dry-run` previews writes; `--operator` / `--account` scope the Gmail OAuth account; `--campaign`, `--lead-id`, and positive `--limit` are explicit diagnostics, while `--all-leads` is a deprecated no-op because all email identities are eligible by default. `--skip-unmapped-discovery` disables the bounded email-first candidate scan; its window/candidate caps have positive CLI overrides. Apply-mode default discovery atomically stores opaque thread-version checkpoints and structured candidates in private mode-0600 `data/gmail/<account>-context-state.json`; the direct API remains the programmatic result path. `--skip-threads` runs only Gemini/Meet note ingestion; `--skip-notes` runs only prospect email-thread ingestion. Google API request/response logging is suppressed and console output is aggregate-only by default. Non-dry-runs write aggregate `WorkflowRun(name="data-sync")` rows for all operators that share the synced Gmail account.
- **`management/commands/granola_notes.py` / `granola_sync.py`** — standalone lookup remains read-only; canonical refresh uses one incremental metadata scan, fetches details/transcripts only when needed, caches unmatched/ambiguous notes, and rematches them after Opportunity links exist. Sync-state lookup and matcher construction share read-only recovery on a confirmed database disconnect or typed connection timeout, at most three attempts with 5/15-second waits and fresh querysets. State lookup completes before creation or attempt-timestamp writes; missing-state creation retains the unique-source race guard outside retries. Matcher retries rebuild all five identity indexes and discard partial indexes; `database_read_retries` sums both operations. Authentication, healthy-connection query errors and caller-owned transactions fail without reconnecting. Exhaustion fails before source coverage advances; matching and ingestion writes are never replayed. Matching is deterministic and loose note-body matching is impossible. Context selection follows the newest recording time across Granola and stored Gemini, using Granola as the richer tie-breaker for the same recording; Granola failure preserves cache/watermark and selects stored Gemini without aborting other CRM surfaces.
- **`management/commands/analyze_lead_qualification.py`** — Offline Codex lead qualification review. Export mode writes leads awaiting qualification to JSON with headline, profile text, company, location, public LinkedIn URL, current state, campaign objective, product docs, and an explicit decision schema. Apply mode reads Codex decisions (`lead_id`, optional `campaign_id`, `qualified`, `confidence`, `icp`, `reason`, `suggested_action`) and creates/updates campaign-scoped Deals: positives become `QUALIFIED` or `READY_TO_CONNECT` with `--ready`, rejects become `FAILED` with `ClosingReason.DISQUALIFIED`. It does not set global `Lead.disqualified=True`, does not call an app LLM, and is not in the daemon live connect loop.
- **`management/commands/sync_crm_v2_context.py`** — default no-write/apply-gated context phase. It establishes the database connection at startup and uses Django's read-only usability probe before email-first reconciliation, Gmail relinking and Granola, replacing a stale connection only outside a transaction. Connection setup retries only Django-wrapped psycopg `ConnectionTimeout` failures up to three attempts with 5/15-second waits and the configured timeout. Inside `sync_gmail_context`, `_load_leads` separately retries only candidate queryset materialization after a confirmed unusable connection or typed connection timeout, with three total attempts and 5/15-second waits. Stored-message deduplication and ownership reads in `gmail.data_sync` likewise retry only their SELECT after a confirmed unusable connection or typed connection timeout, outside transactions, at most three attempts with 5/15-second waits. Each attempt rebuilds the queryset and discards partial results before identity checks; completed mailboxes, Gmail requests, ingestion writes and checkpoints are never replayed. Aggregate `gmail_database_read_retries` appears in mailbox output and receipts, and exhaustion remains fatal. `_record_workflow_runs` writes all operators' receipts for one mailbox in a separate atomic transaction. Only a connection failure before commit begins permits retrying that rolled-back group (three attempts, 5/15-second waits); commit uncertainty and caller-owned transactions never permit retry. Earlier committed receipts and deferred-item counts are preserved. Aggregate warnings and `database_phase_checks` report connection recovery; exhaustion fails without source-coverage claims. Authentication, healthy-connection query and phase failures propagate. It refreshes Gmail conversations while retaining stored Gemini notes, strictly creates only validated corporate email-first Leads from private discovery state, relinks Gmail only when new Leads require it, and incrementally syncs Granola. Output is aggregate-only and it never sends.
- **`management/commands/preview_crm_v2.py`** — reads configured Sales Motion accounts, resolves the database-backed active-account universe, and writes a private mode-0600 review artifact. It reads neither the CRM workbook nor People and mutates neither DB nor Sheets.
- **`management/commands/refresh_crm_v2.py`** — canonical locked reconciler/Actions publisher. Default mode runs the exact DB mutation path under rollback and performs zero Sheet writes. Routine apply requires manual `Active Accounts`, generated `Actions`, and no legacy canonical titles; reads the exact bound Opportunity IDs plus exact-ID Owner/Stage changes from Active Accounts; cancels replaceable generated Actions outside that scope; then stages, urgency-sorts, formats, verifies, and atomically replaces Actions alone with in-scope rows. Human-authored database tasks outside scope remain untouched. DB failure after title activation invokes exact title compensation and post-commit cleanup removes the archived Actions copy. It never reads or publishes People and never writes Active Accounts.
- **`management/commands/sync_active_account_people.py`** — locked preview/apply entrypoint for the Active-Accounts-scoped People projection. The Windows daily wrapper runs it after context and before LinkedIn Pending.
- **`management/commands/sync_linkedin_pending.py`** — locked preview/apply entrypoint for the incremental `LinkedIn Pending` projection. The Windows daily wrapper runs it after People. Health requires successful completion of context, People, and LinkedIn Pending and a terminal success marker for the run. The builder retries only typed connection timeouts or confirmed unusable database connections outside transactions (three attempts, 5/15-second waits, configured connection timeout unchanged). Each attempt reconstructs both source queries, rows and counts before returning; exact thread/owner and reply checks still apply. Aggregate `database_read_retries` reaches the normal JSON report. Authentication and healthy-connection query errors propagate; exhaustion fails before publication. Sheet writes and completed workflow phases stay outside the retry scope.
- **`management/commands/configure_active_accounts.py`** — explicit, unscheduled one-time conversion from the former generated 17-column Active Accounts projection to the nine-column Attio-style manual ledger. Preview is default; `--apply` takes a full private workbook backup, writes and verifies a clean staging tab, swaps it into place, and deletes the archived source only after success. The daily workflow never invokes it.
- **Windows CRM health notification** — the notifier strips mixed-encoding NUL padding and bounds escaped Slack excerpts while retaining full aggregate reports in the local log/stdout.
- **`management/commands/refresh_crm.py`** — retired legacy publisher. It refuses to run once either `Active Accounts` or `Actions` exists and must not be scheduled or used as a fallback.
- **`management/commands/generate_followups.py`** — canonical Codex draft queue by default. Export contains persisted, explicitly owned current Actions plus bounded conversation/context after eligibility. Apply validates Action/Opportunity/Lead IDs and the full semantic fingerprint atomically, fills only a blank draft/channel, and republishes through routine CRM v2; it never sends. The former lead/name tab rebuild requires explicit `--legacy`.
- **Sales Navigator exports (`management/commands/export_sales_search.py`, `export_sales_list.py`, `export_sales_saved_searches.py`)** — Read-only people-search/list exporters using the dedicated `SALES_NAV_LINKEDIN_USERNAME` / `SALES_NAV_LINKEDIN_PASSWORD` session. `export_sales_saved_searches` opens the live Saved searches panel, validates and scopes lead-search links by an explicit non-blank name prefix (default `FMKT |`) plus an optional exact name suffix, and exports every match in one authenticated session without saving leads or changing LinkedIn state. `linkedin/actions/sales_nav_saved_searches.py` owns UI discovery and fail-closed link validation; `sales_nav_list.py` binds the captured XHR to the exact saved-search ID and, because LinkedIn emits an earlier unfiltered response with that same ID, accepts only the structurally valid response whose non-empty `query` clause carries the active filters. It also validates pagination and fails on repeated or structurally malformed pages. `sales_nav_export.py` owns shared profile resolution and atomic `<name>.partial.csv` → final CSV publication. A private mode-0600 JSON manifest records each search ID, source URL, output file, filters, per-search limit, counts, status, and error. Limited runs are `limited_complete`; `--resume` requires the same account, prefix, optional suffix, saved-search inventory, and limit, then skips only manifest-verified completed CSVs with unchanged row counts. All exported CSVs remain compatible with `add_seeds --csv` and include review metadata: `Profile URL`, `First Name`, `Last Name`, `Company`, `Title`, `Geo Region`, `Degree`. Prefer ignored `artifacts/leads/` for exploratory exports and keep `leads/` for intentional import-ready inputs.
- **`management/setup_crm.py`** — Idempotent CRM bootstrap (Site creation).
- **`admin.py`** — Django Admin: Campaign, LinkedInProfile, SearchKeyword, ActionLog, Task, ChatMessage.
- **`django_settings.py`** — requires Postgres through `DATABASE_URL` for every non-test runtime and fails closed when it is absent; pytest alone receives in-memory SQLite. Apps: crm, chat, linkedin.

## Realtime Inbound Message Listener (`linkedin/realtime/`)

Near-realtime detection of inbound LinkedIn DMs. Gated by `ENABLE_REALTIME_LISTENER` (`conf.py`, default `false`). Any failure degrades gracefully to the existing polling path — realtime is an enhancement, not a dependency.

### Architecture: Separate Child Process (v2)

The listener runs as a **separate child process** — `manage.py listen_realtime` — which the daemon spawns and supervises via `linkedin/realtime/supervisor.py` (`ListenerSupervisor`). This is the key architectural decision: the listener does NOT run in-process with the daemon.

**Why a separate process is required.** Playwright's sync API is built on a greenlet model: one event loop per process, and CDP event handlers and Playwright's task loop share it. An earlier in-process design (v1) attempted to drive CDP `Network.dataReceived` event callbacks while the daemon's task loop also drove sync Playwright — this corrupted Playwright's sync greenlet state and made the approach unworkable. Running the listener in its own process gives it a clean, independent Playwright/asyncio loop with no contention.

**Persistent browser context.** The daemon launches Chromium using `launch_persistent_context` (storing state under `data/profile-<account>/`) with a fixed `--remote-debugging-port` controlled by `LISTENER_CDP_PORT` (default 9222, localhost-only). This port is opened when `ENABLE_REALTIME_LISTENER` or `ENABLE_LINKEDIN_FEED_COLLECTOR` is on. The listener calls `connect_over_cdp` to attach to this already-running browser and shares its one browser context — one device fingerprint, one cookie jar. From LinkedIn's perspective this looks like one browser with two tabs, not two browsers, which is the correct bot-detection posture.

**`StandaloneLinkedInSession`** (used by `backfill_messages` and sales-nav flows) stays on `launch()` + per-account JSON cookie files (`data/<label>_cookies.json`). It is not migrated to a persistent context; only the daemon uses `launch_persistent_context`.

### Modules

- **`supervisor.py`** — `ListenerSupervisor`: spawns `manage.py listen_realtime` as a subprocess, restarts it on unexpected death, gives up after 5 consecutive spawn failures, and runs/stops the child according to listener-specific hours (`LISTENER_ACTIVE_START_HOUR`, `LISTENER_ACTIVE_END_HOUR`, `LISTENER_REST_DAYS`) rather than outbound active hours. It takes the daemon's `ListenerCatchup`: just before each spawn it reads the missed-reply window from the old heartbeat, and after a successful spawn it requests and runs that catch-up (see Missed-reply catch-up below).
- **`listener.py`** — `run_listener` / `_run_one_connection`: calls `connect_over_cdp` to attach to the daemon's browser and owns one `/messaging/` tab in the shared context, separate from the daemon's working tab. Before navigation it atomically records the exact CDP target ID in ignored `data/listener-tab-<account-hash>-<port>.txt`. Reconnects and replacement processes reuse that target if still present; an obsolete target is replaced. It never adopts or closes tabs based on URL, so untracked tabs from older code and manual/outbound tabs remain untouched. Successful close removes the record; a failed close after CDP loss retains it for recovery. SIGTERM/SIGINT set a cooperative stop event, with the browser pump checking at most one second apart while preserving the configured heartbeat interval. The supervisor waits for shutdown, then kills/reaps a stuck child after 20 seconds. Playwright connection errors retry; unexpected errors propagate. The tab enables the CDP `Network` domain, calls `Network.streamResourceContent` to opt in to streaming, and receives `Network.dataReceived` events carrying base64-encoded SSE bytes. Lifecycle, recovery, signal, and supervisor tests are included in isolated campaign QA.
- **`sse.py`** — `RealtimeSSEBuffer`: accumulates base64-encoded CDP stream chunks, decodes them, and frames the raw bytes into complete SSE events (splitting on `\n\n`).
- **`parser.py`** — `parse_realtime_event(raw_event) → ParsedRealtimeMessage | None`: decodes the SSE `data:` payload as JSON, walks LinkedIn's realtime envelope, and extracts sender URN, conversation URN, message URN, body text, and `sent_at` timestamp. Returns `None` for non-message events (presence pings, typing indicators, etc.).
- **`handler.py`** — `handle_realtime_event(raw_event, account_label)`: orchestrates parse → lead lookup → `persist_thread` → `stamp_inbound_linkedin_reply` → `deliver_reply_notice` (which claims the message's notice, then calls `notify_message_received`). Outbound echo events are persisted for thread completeness but not Slack-notified. Inbound replies stamp `Deal.last_reply_at`; if the matching Deal is still `Pending`, it is promoted to `Connected` and `connected_at` is set from the reply timestamp. Reply Slack notifications include the full Slack-safe quoted message body, preserving line breaks and only truncating near Slack's 3000-character section limit, and carry the triggering LinkedIn `thread_external_id` so the manual-reply modal can show the right sender-specific thread when one Lead is shared across operators. Slack notification HTTP uses certifi's CA bundle so daemon hosts with stale system trust stores still post reliably. All exceptions are caught and logged so a bad event never crashes the listener.
- **`heartbeat.py`** — Writes and reads `data/listener-heartbeat-<account>.json` (timestamp + account label). Updated by the listener process every `LISTENER_PUMP_SLICE_SECONDS`; read by the missed-reply catch-up to find when the previous listener was last alive.
- **`lead_lookup.py`** — `resolve_lead_for_realtime(conversation_urn, sender_urn) → Lead | None`: queries the DB first by conversation URN (matched against `crm.Message.thread_external_id`), then falls back to sender member/profile URN (matched as a substring in `Lead.description`). If the conversation history points at one of our own operator profiles, a different sender-URN lead wins so old self-profile thread pollution does not suppress inbound alerts. A legacy RB2B visitor's exact member URN is the last fallback, for any receiving sender; the handler always saves, stamps and stops, and posts a legacy-linked lead's notice through the attributed durable outbox (`legacy_rb2b`, retried by `NotificationRetryWorker`).
- **`reply_notice.py`** — `deliver_reply_notice(message, lead, operator)`: one Slack reply notice per inbound LinkedIn message. It claims the notice on the message row (`Message.raw["slack_reply_notice_at"]`, row-locked) before posting and releases the claim if the post fails, so the listener, the catch-up and `backfill_messages` never announce the same reply twice, and a reply another path saved silently can still be announced. Legacy-linked leads keep their durable outbox. No schema change.
- **`catchup.py`** — the missed-reply catch-up. `catchup_window(username)` turns the last heartbeat into a window (2 minutes of overlap, capped at 72 hours); `catch_up_missed_replies(session, operator, since, conversation_urns=None, apply=True)` pages the Messaging inbox newest-first back to `since` (reusing `discover_inbox_leads.iter_inbox_conversations` with a `cutoff`), or reads only named threads, and feeds every message in the window through the listener's path (lead lookup, `persist_thread`, `stamp_inbound_linkedin_reply`, `deliver_reply_notice`, auto phone enrichment when enabled). `ListenerCatchup` schedules it from the daemon: one run per new listener process, throttled to one run per 10 minutes with throttled windows merged, errors reported to ops Slack (`notify_error`) without unwinding the daemon loop, and one `notify_degraded` alert when a run was capped, stopped at 40 conversations or could not read a thread.

### Why CDP `Network.streamResourceContent`, Not `eventSourceMessageReceived`

LinkedIn's `/realtime/connect` endpoint delivers a `text/event-stream` body over a regular `fetch()` call — it is not opened via the browser's native `EventSource` API. Playwright's `page.expect_event("websocket")` and CDP's `Network.eventSourceMessageReceived` only fire for native `EventSource` connections; they produce zero events here. The correct tap is `Network.streamResourceContent` (to opt in to streaming) followed by `Network.dataReceived` events, whose `data` field carries base64-encoded chunks of the raw SSE bytes. This was verified against a live LinkedIn session.

### Data Flow

```
CDP Network.dataReceived (base64 chunk)
  → RealtimeSSEBuffer.feed() → complete SSE event string
  → parse_realtime_event()   → ParsedRealtimeMessage | None
  → handle_realtime_event()
      → resolve_lead_for_realtime()  → Lead | None
      → persist_thread()             → crm.Message (idempotent)
      → stamp_inbound_linkedin_reply()
      → deliver_reply_notice()       → notify_message_received() → Slack (replies webhook)
```

### Lifecycle

- **Supervisor**: `ListenerSupervisor` runs inside the daemon. It spawns `listen_realtime`, watches for unexpected exits (restart), gives up after 5 consecutive failures, and runs/stops the child according to listener-specific hours. Defaults are 0–24 with no rest days, so inbound Slack notifications can continue while outbound automation sleeps.
- **Reconnect**: inside the listener process, `_run_one_connection` wraps a single CDP session; `run_listener` loops around it so a dropped CDP connection triggers a clean reconnect without a full process restart.
- **Missed-reply catch-up**: the listener is off outside its listener hours and between a crash and its respawn, so a reply can arrive while nothing listens. The connection sweep or a follow-up may later save that reply as a side effect, but those paths never post to Slack. So every time the supervisor starts a new listener process (each morning, after a crash, after a daemon restart), the daemon reads the old listener's last heartbeat and runs `catch_up_missed_replies` on its own thread and logged-in session before carrying on. It pages the inbox back to the last heartbeat minus 2 minutes, reads each thread active in that window (2–5 s random pause between reads), and announces each inbound message in the window that has not had a notice, including replies the sweep saved silently. Windows longer than 72 hours are capped, runs stop at 40 conversations, and a capped, truncated or partly failed run posts one ops alert. No heartbeat file means no known window: the run is skipped with a warning. The old startup prompt (and `LISTENER_CATCHUP_GAP_MINUTES`) is gone.
- **Manual catch-up**: `manage.py catch_up_replies` runs the same catch-up for a chosen window (`--since <ISO, UTC unless an offset is given>` or `--hours N`), optionally limited to `--lead <id>` (that Lead's stored threads in this mailbox) or `--thread <conversation URN>`. It must run on the machine where the sender's daemon runs: it attaches to the daemon browser over CDP, opens one owned tab (the feed collector's `_feed_page`), reads LinkedIn through that session and closes only its tab; it never logs in or sends. It previews by default (reads LinkedIn, writes and posts nothing, lists each reply it would announce) and writes/posts only with `--apply`. Reruns never post a reply twice.

```bash
.venv/bin/python manage.py catch_up_replies --hours 12
.venv/bin/python manage.py catch_up_replies --since 2026-09-10T00:00 --lead 10547 --apply
```

`backfill_messages` remains the slow per-Lead resync. It snapshots existing LinkedIn message IDs before each thread fetch; after the thread is persisted, newly created inbound `crm.Message` rows go through the same `deliver_reply_notice` claim, so a reply already announced by the listener or catch-up is not announced again. The query includes normal sender-scoped `Connected`/`Completed`/`Failed` Deals plus owned `Pending` Deals that already have a stored LinkedIn thread, so replies to invite-note threads are not left as Invite Sent. Inbound replies use the same `stamp_inbound_linkedin_reply` repair path as realtime. `--skip-prereq-gate` bypasses its interactive staleness prompt.

## Enrichment (`linkedin/enrichment/`)

Phone-number enrichment, **operator-triggered from Slack**. The
`EnrichmentWorker` always runs; auto-enqueue phone lookup on every inbound reply
is opt-in via `ENABLE_AUTO_PHONE_ENRICHMENT` (`conf.py`, default off). Email
enrichment is not Slack-triggered: it is the browserless prerequisite for the
campaign Gmail sequence, gated by `Campaign.enable_gmail`.

**Trigger.** Every inbound-reply Slack notification (`notify_message_received`)
carries a "Reply on LinkedIn" button, a "Lead context" button, plus a
"📞 Get phone number" `static_select` menu — waterfall (default) /
bettercontact / leadmagic / prospeo. The operator's pick/button/modal submit is
POSTed by Slack to a Vercel serverless function (`api/slack_enrich.py`), which
verifies the Slack request signature (`SLACK_SIGNING_SECRET`, HMAC-SHA256) and
routes each Slack intention through an explicit action-id-to-handler dispatch table.
Enrichment picks parse `(lead_id, provider)` and INSERT an `enrich_phone`
`Task`; reply modal submits INSERT a daemon-dispatched `manual_reply` `Task`.
The function uses raw `psycopg` (no Django import), and `SLACK_BOT_TOKEN` is
required for `views.open` / `views.update`; queued status updates prefer the
interaction `response_url` and fall back to `chat.update` when metadata is
available, while daemon sent/failed status uses `chat.update` with the task's
saved Slack blocks. Manual reply sends opt into detailed send exceptions, so a
browser/UI send failure records the underlying send reason plus the diagnostic
screenshot/HTML folder path in `Task.error` instead of only a generic lead id.
The reply modal opens before any database read, because Slack's trigger_id
expires 3 seconds after the click: `views.open` shows the reply box with a
"Loading lead context" line, then one raw-SQL `fetch_lead_context` read fills
the opened view through `views.update` with that view's hash (unchanged input
IDs keep anything already typed; a hash conflict from a started draft just
skips the fill). The filled modal renders, top to bottom, the Lead context profile (`render_reply_lead_context_blocks`: the
same name/ICP/Role/company/title/sender fields and profile summary as the Lead
context modal, plus any saved sender/thread AI summary, without that modal's
buttons or saved draft), then a compact transcript of the recent LinkedIn
`crm.Message` thread, then the reply textbox. The Lead context blocks are not
copied into `private_metadata`; draft updates keep them because they reuse the
open view's blocks;
its bottom-left "Draft reply" action calls the configured OpenAI-compatible
endpoint (`LLM_API_KEY`, `AI_MODEL`, optional `LLM_API_BASE`) and fills the
reply textbox with the suggested LinkedIn reply. Drafts use a larger recent
thread window and are prompted to warm up the conversation, clarify the ask,
and avoid pitching Boundera unless product context is needed. New reply/context buttons
scope that preview by the triggering `thread_external_id`, while legacy
buttons fall back to the latest inbound LinkedIn thread for that lead. The
Lead context modal fetches deterministic Lead/Deal/profile/thread context via
raw SQL; its AI summary button updates the same modal. Generated summary/draft
text is saved to `linkedin.SlackLeadContextArtifact`, scoped by `(lead,
operator, thread_external_id, kind)`, so closing and reopening context/reply
flows can reuse the latest sender-specific sections. Slack `private_metadata`
only carries a compact open-modal cache while another action runs; when that
cache is too large, the reply-modal thread preview is discarded before the
original Slack source blocks so queued/cancel/sent status updates can still
replace the source notification. The loading row and newly generated section
render at the bottom of the active modal so progress and result appear below
existing context. The queued Slack status includes a cancel button whose
payload points at the inserted task id; cancelling deletes the task only if it
is still pending. If the context/preview fetch fails, the reply modal stays a
usable textbox with a "couldn't load" line. Slack closes a modal only when it
hears back within 3 seconds (on 2026-11-06 slow database connections made
Queue reply take 4–6 seconds, so the modal stayed open over a generic error
although the reply had queued). Queue reply therefore answers `clear` at once
and inserts the Task after the acknowledgement through `_after_ack`, the same
Vercel `wait_until` lifecycle the private drafts use; the reply modal's context
fill runs the same way. The after-ACK insert retries a dropped connection three
times with 8-second connects (identical text reuses a pending Task) and then
marks the source notification "queued" with its Cancel button, or "not queued"
with the reply text quoted so it is not lost. Outside that runtime, or when a
submission has no source blocks to report on, the work runs before answering:
every database connection in `api/slack_enrich.py` goes through `_db_connect`
(2-second connect and statement timeouts), so a slow database returns a modal
error saying the reply was not queued rather than a 500. Failures log only the
stage, elapsed time and the Slack error code or exception class. On the worker, the direct-thread send waits for
the visible message composer rather than the page `load` event, which LinkedIn
messaging can fail to fire; a missing composer fails before typing, and no
load wait follows the Send click, so a slow page cannot report a delivered
reply as failed. The `Task` table is the entire contract between
the function and the daemon — they never talk directly. The function dedups
against an existing `PENDING`/`RUNNING` `enrich_phone` task for the same
`(lead, provider)` (best-effort — a duplicate is harmless); two *different*
providers can be queued for one lead at once. Separately, the realtime
listener's handler (`linkedin/realtime/handler.py`) can still auto-enqueue a
`waterfall` task on a persisted inbound reply when `ENABLE_AUTO_PHONE_ENRICHMENT`
is on, with the same per-`(lead, provider)` dedup. Either path writes
`payload={lead_id, bettercontact_request_id, provider}`.

**Post-accept Gmail trigger.** When a lead reaches `CONNECTED`, the connect
path, sweep path, and no-reply backfill command call
`gmail.handoff.maybe_schedule_gmail_sequence`. The helper checks DB-local stop
conditions, suppression, Gmail enablement, and operator Gmail mapping. For a
version-bound Deal it creates or reloads the immutable enrollment, materializes
the first `gmail` delivery from that version, and puts its delivery/version
identity on either `gmail_follow_up` or `enrich_email`; email enrichment carries
the same identity forward after it finds an address. The Gmail worker validates
the exact Deal/enrollment/operator/version/step binding, reads only the frozen
subject/body, rejects versioned media because attachments are unsupported, and
materializes each successor from the same enrollment. For an unbound Deal only,
the helper uses `resolve_icp(lead)` and legacy sender JSON. Gmail and LinkedIn
steps use independent `delay_hours`; Gmail step 0 is anchored to
`Deal.connected_at`, while later Gmail steps are anchored to the previous Gmail
send time so catch-up runs cannot compress the sequence. A failed or skipped
Gmail task does not block later LinkedIn steps, and a failed LinkedIn step does
not block Gmail. Both lanes stop on any persisted inbound LinkedIn or Gmail
reply. Fractional `delay_hours` remain valid.

**Gmail package.** The top-level `gmail/` package owns the Gmail post-accept lane:
OAuth/token loading (`auth.py`), Gmail API send/search (`client.py`), scheduling
(`handoff.py`), the worker loop (`worker.py`), task handlers
(`tasks/enrich_email.py`, `tasks/follow_up.py`), and email sequence copy
(`icp_emails.json` via `templates.py`) for the legacy unbound path. That legacy
Gmail store remains separate from legacy `linkedin/icp_messages.json`; neither
is consulted by a version-bound Deal.
`gmail/auth.py` maps Arian and Leili to `arian_boundera`, while Athena, Eddy,
and Chuka use `eddy_boundera`; Chuka sends as `eddy@getboundera.com`, which is a
verified alias on that OAuth account.
On the unbound path, missing Gmail copy for a sender/ICP/step is treated as that
lane being disabled for the lead and skips cleanly; malformed template rows
still fail loudly. Legacy Gmail subjects/bodies are parsed against an explicit
placeholder allowlist
(`first_name`, `last_name`, `company_name`, `my_name`, `our_company_name`,
`our_website_url`) before rendering, `company_name` uses the same safe
`Unknown Company` fallback as LinkedIn copy, and
`manage.py validate_gmail_templates` renders every checked-in Gmail step with a
fake lead as a pre-send guard. In the legacy sender-tab pull path, blank email
subject/body cells for an otherwise valid ICP row save that sender/ICP's Gmail
block as an empty list so stale JSON copy cannot keep sending after an operator
clears the Sheet. Bound sends instead persist the delivery, enrollment, version,
audience, step, and variant identifiers in `crm.Message.raw`, so deduplication
and audit do not depend on mutable copy.
`manage.py gmail_oauth` creates per-account tokens under `data/gmail/`;
tokens request Gmail send, compose/draft, settings, and readonly scopes. The
send-capable token remains an operational secret shared by the Gmail worker, so
credential isolation from interactive development is a separate deployment
boundary. At the application boundary, `GmailClient.send_message()` requires a
single-use `GmailDeliveryPermit` issued from a persisted, already-claimed
`gmail_follow_up` or `drip_gmail` Task and bound to the exact operator, mailbox,
recipient, subject, body, thread metadata, and RFC Message-ID. The client
consumes that permit before any Gmail provider request. Production tests keep
the two canonical worker handlers as the only `send_message()` call sites, and
there is no one-off live-send management command.

`gmail/data_sync.py` is the Gmail-backed replacement for the Gmail-accessible
parts of the old Claude data-sync workflow. `manage.py sync_gmail_context` uses
the same OAuth tokens to batch-search every exact `Lead.email` without consulting
Deal state or `Lead.disqualified`, fetches each unique thread once, maps RFC
participants exactly, filters automated replies/newsletters, and persists human
messages through `linkedin.notifications.gmail_threads.persist_gmail_threads`.
It also scans a bounded recent mailbox window for exact bidirectional external
participants not represented by a Lead and returns them as structured review
candidates; it never guesses a company from message text or auto-creates a Lead.
The command separately searches Gmail-delivered Gemini/Meet note emails from
`gemini-notes@google.com` or `meetings-noreply@google.com`. Note emails attach to existing `crm.Meeting`
rows by title/date; when no meeting row exists, the command creates a synthetic
Meeting only if the note title uniquely identifies one Lead. Generic notes are
reported as unmatched rather than guessed. Successful non-dry-runs write
`WorkflowRun(name="data-sync")` for every operator mapped to the synced mailbox,
so the followup workflow's freshness check sees this direct-Gmail sync. This
path does not fetch Google Calendar attendee metadata or full Drive docs; those
still require Calendar/Drive API support if Gmail's note email is missing or
ambiguous.

Each daemon starts its `GmailWorker` with the daemon's resolved operator handle,
and `Task.objects.next_gmail(operator=...)` filters on `payload.operator`. This
keeps multi-node deployments from letting one sender's daemon claim another
sender's Gmail task and fail because that local node lacks the mapped OAuth
token.

**Worker.** `run_daemon` always starts one HTTP-only `EnrichmentWorker` background
thread per canonical sender, independent of active hours. Email Tasks are scoped
to that exact operator; legacy phone Tasks remain a shared queue. `_claim_next`
locks one due row with `SELECT FOR UPDATE SKIP LOCKED` and stamps RUNNING in the
same transaction, so simultaneous workers cannot claim the same row. Startup
recovers only scope-matching RUNNING Tasks older than `TASK_RUNNING_STALE_MINUTES`
(unknown start times also require an old creation date). Fresh work and another
sender's email are untouched; identity, due dates and provider request IDs survive.
Provider results end as COMPLETED/FAILED. The browser loop and its healer exclude
enrichment Tasks; `GmailWorker` consumes sends, not lookups. The old
`Task.objects.next_enrichment()` is a diagnostic read, never a runtime claim.

**Waterfall.** `run_waterfall` (`waterfall.py`) iterates a provider chain.
`handle_enrich_phone` routes on the task payload's `provider` field: the
default `"waterfall"` runs the full `PROVIDER_CHAIN`; a specific provider name
(looked up in `PROVIDERS_BY_NAME`) runs that provider only, with **no
failover** — an unrecognized name logs a warning and falls back to the full
chain. The full chain is BetterContact → LeadMagic → Prospeo. `FOUND`/`NOT_FOUND` is terminal
(BetterContact's `NOT_FOUND` is authoritative — it is itself a 20+ provider
waterfall); `API_FAILURE` escalates. BetterContact is async (submit → poll,
resumable via the persisted `bettercontact_request_id`) and short-circuits to
`API_FAILURE` when the lead lacks the `last_name`/`company_name` its submit
needs. LeadMagic and Prospeo are synchronous and LinkedIn-URL native.
Providers implement the `PhoneProvider` protocol (`base.py`); transport calls
use certifi's CA bundle so daemon hosts with stale system trust stores can
still reach provider APIs. Transport failures raise `HttpError`
(→ `API_FAILURE` with structured status/body metadata persisted to
`Task.error` by the worker plus a cooldown-gated ops Slack degraded alert
keyed by provider/reason/status), malformed responses raise `EnrichmentError`.

**Email enrichment.** `handle_enrich_email` uses `BetterContactEmailProvider`,
which submits BetterContact in email-only mode:
`enrich_email_address=true`, `enrich_phone_number=false`. The parser reads the
email result separately from the phone result and stores a normalized email in
`Lead.email`. `Lead.email_providers_tried` records definitive email provider
answers (`FOUND` or `NOT_FOUND`); `API_FAILURE` is not recorded so it remains
retryable. On `FOUND`, the handler queues `gmail_follow_up` step 0. On
`NOT_FOUND`, it records the tried provider and stops the Gmail cadence for that
lead. On `API_FAILURE`, it leaves the provider retryable and marks the task
failed.

**Outcome (multi-number).** `handle_enrich_phone` (`linkedin/tasks/enrich_phone.py`)
lets a lead carry many numbers. `Lead.phones` is a JSON list of
`{number, provider, found_at}` — `FOUND` appends one entry (deduping a number
already present); `Lead.phone_numbers` is a bare-string convenience property.
`Lead.phone_providers_tried` records every provider that returned a definitive
result (`FOUND` or `NOT_FOUND`); `API_FAILURE` is not recorded, so it stays
retryable. Skip is per-provider — a single-provider task skips if that
provider is already in `phone_providers_tried`, but first returns a cached
`Lead.phones` number for that same provider when one exists so the provider API
is not billed again for legacy/manual rows. A waterfall task first returns any
cached phone from the provider chain, otherwise runs only providers not already
in `phone_providers_tried`, and skips once every provider is tried.
`FOUND`/`NOT_FOUND` post a Slack message via
`notify_phone_enriched`; all-`API_FAILURE` posts nothing and marks the task
`failed`.

## Node Monitoring (`linkedin/monitoring/`)

Liveness + degraded-state monitoring with no third-party service. Each
daemon is a "node"; the design relies only on Neon and the ops Slack
webhook. Gated by `ENABLE_NODE_MONITOR` (default on).

**Peer liveness — "is the daemon process alive".** A dead daemon cannot
report its own death, so peers report it. The `NodeMonitor` background
thread (`node_monitor.py`, same start/stop pattern as `EnrichmentWorker`)
runs every `MONITOR_INTERVAL_SECONDS`:

1. **Heartbeat** — `write_heartbeat()` stamps this node's `DaemonHeartbeat`
   row (`linkedin` app; one row per sender, keyed by the resolved operator
   handle) with `last_alive = now()` and clears `down_alerted_at`.
2. **Peer scan** — `check_peers()` considers every *other* node whose
   `LinkedInProfile.active` DB switch is enabled; a monitored peer whose
   `last_alive` is older than `PEER_STALE_MINUTES` is reported down to the
   ops Slack channel via `notify_degraded`. Historical heartbeat rows for
   inactive profiles are ignored.

The thread runs through the daemon's off-hours sleeps (separate thread),
so the heartbeat reflects "process alive", not "actively working".
`down_alerted_at` is an atomic claim+cooldown marker: the peer that wins
the `filter(...).update(down_alerted_at=now)` posts (so N peers don't all
alert for one outage), and the row is re-claimable only after
`DEGRADED_REALERT_HOURS`. `last_alive = NULL` means intentionally stopped —
the daemon calls `clear_heartbeat()` on a clean empty-queue exit so peers
don't false-alarm. For an intentionally retired sender, clear the `active`
checkbox on its LinkedIn profile in Django Admin; the checkbox is editable
directly from the profile list. It is authoritative even if the sender remains
listed in `EXPECTED_OUTBOUND_SENDERS`. **Coverage needs ≥2 daemons running**:
a lone daemon has no peer to watch it (an accepted limitation).

**Sender activity — "is the alive sender actually progressing".** The same
`NodeMonitor` tick also runs `check_expected_sender_activity()`. Expected
senders come from `EXPECTED_OUTBOUND_SENDERS` when set, otherwise from active
LinkedIn profiles that own active campaigns. After
`SENDER_ACTIVITY_GRACE_MINUTES` from the active-day start, an expected sender
with work should have outbound `ActionLog` rows. A fresh heartbeat plus stale
due outbound work and no recent `ActionLog` for
`SENDER_ACTIVITY_STALE_MINUTES` alerts as "outbound activity looks stuck".
Before declaring a sender stuck, the checker calls
`LinkedInProfile.can_execute()` for the due action types. If the sender is
blocked by the daily/weekly connect or follow-up limit, it alerts as "hit a
rate limit" and does not classify the outbound lane as stuck.
`DaemonHeartbeat.activity_alerted_at` is the atomic cooldown marker for this
class of alert. Healthy observations do not clear it: peer daemons can use
different runtime rate-limit overrides, and clearing the shared marker from a
different view would re-alert every monitor interval. The marker therefore
suppresses every activity alert for the full `DEGRADED_REALERT_HOURS`. This
separates healthy cap exhaustion from "monitor thread is alive but the outbound
lane is not making progress", which plain heartbeat liveness cannot see.

**Degraded detection — "alive but not working".** Runs inside the daemon,
which is the only thing that can observe its own state (`degraded.py`):

- **`TaskFailureTracker`** — an in-process consecutive-failure counter
  wired into the daemon's task-dispatch loop (`record_success()` /
  `record_failure()` around each handler call). One instance per process,
  so it is sender-scoped by construction — no DB query, no `Task.operator`
  column. `TASK_FAILURE_STREAK_THRESHOLD` failures in a row → one alert.

Listener heartbeat files are still written for the missed-reply catch-up, but there is
no self-alerting "realtime listener looks stuck" check. All monitoring alerts
route to the ops Slack channel (`SLACK_WEBHOOK_URL`). Monitoring is an
enhancement — tick exceptions are logged and never crash the outreach daemon.

## LinkedIn Feed Collection

**Browser recovery and diagnostics.** The collector allows three bounded browser attempts for Playwright timeouts and closed/crashed targets. Every attempt creates a fresh CDP transport and a new collector-owned page; retrying `goto` on a stalled target cannot recover an unresponsive renderer. Cleanup closes only that page, never the daemon's persistent context or listener tab. Saved post identities and counters survive recovery, while per-page traversal/idle detection starts over to let a replacement page scroll past already-saved content. Unexpected application/database failures are logged and re-raised without retries. A rotating `data/logs/linkedin-feed-collector.log` records job identity, navigation status, scan timing/counts, recoveries and final errors without cookies or post/message bodies.

The owned tab is created with `Target.createTarget(url=FEED_URL)` so its initial navigation starts at the browser level. The separate `new_page()` then `goto()` sequence reproduced an unresponsive blank target in the shared Windows Chromium session, even with fresh connections. The collector resolves the returned exact target ID to a Playwright page, waits for the feed document within the startup deadline, and closes that ID on every exit path. Concurrent tabs from other workers are never selected by URL/order or closed. It still uses the existing authenticated persistent browser, not a new login or profile.

Menu-derived permalinks are cached in a page-local WeakMap keyed by DOM node plus exact rendered text. Changed/recycled cards require a fresh lookup; failed lookups are not cached. Existing activity attributes or specific links avoid menu actions altogether. New lookups retain their configured action delays, but repeated scans no longer reopen all unchanged cards' menus.

Connection refusal/reset during CDP attach also uses the bounded recovery budget, allowing a briefly unavailable daemon browser to return. This classification is attach-only; unrelated application/selector errors still fail immediately.

The feed feature is split into collection and Codex-reviewed analysis. Collection saves LinkedIn home-feed posts visible to each sender account. The app never calls an analyzer LLM for this lane; a daily Codex automation reads the exported review queue, decides which posts matter, then applies structured decisions back to the DB. Slack alerts are sent only when Codex decisions mark high/urgent hits.

**Trigger.** `daemon_supervisor.py` is the daily wake-up process. When `ENABLE_LINKEDIN_FEED_COLLECTOR=true`, it starts a nonblocking child after `LINKEDIN_FEED_COLLECTION_HOUR:LINKEDIN_FEED_COLLECTION_MINUTE` in `LINKEDIN_FEED_COLLECTION_TIMEZONE` (default 17:00 America/Toronto):

```
.venv/bin/python manage.py collect_linkedin_feed
```

The supervisor tracks the child separately from the main daemon, so feed scrolling cannot block daemon restarts or git polling. A nonzero collector exit is retried after `LINKEDIN_FEED_COLLECTION_RETRY_MINUTES`.

For manual historical collection, `manage.py collect_linkedin_feed --backfill-days 14 --max-posts 1000 --stop-after-seen 200` bootstraps one bounded sender/day timeline job per local collection date for the current daemon sender. Jobs run oldest-to-newest so each completed day becomes the cutoff for the next day. `--since-days 14` remains available as a coarse one-off scan to `now - 14 days`, but it does not preserve daily timeline windows.

**Browser/session.** The collector resolves the same daemon account as outbound automation (`get_daemon_handle()` -> `LinkedInProfile` -> `resolve_operator()`), connects to the daemon's existing Chromium over CDP (`LISTENER_CDP_PORT`), opens a new `/feed/` page in the shared context, extracts visible post cards, closes its tab, and exits. There is no standalone LinkedIn login fallback in v1; if CDP is unavailable, the job fails cleanly and becomes retryable.

**Sequential cutoff.** Each job computes a sender-specific cutoff before scrolling. If a previous completed job exists for the same `(operator, account_username)`, the cutoff is that job's `scheduled_for` plus `LINKEDIN_FEED_COLLECTION_CUTOFF_OVERLAP_MINUTES` (default 1). If this is the first job, the cutoff is the previous local day's scheduled collection time plus the same overlap. LinkedIn's rendered relative labels (`5h`, `1d`, `2w`, etc.) are parsed into approximate `posted_at` values; once the collector reaches a parsed post timestamp at or before the cutoff, it stops without saving that older post. Historical `--backfill-days` jobs also pass an upper bound: older days stop claiming posts after that day's scheduled collection time, and today's job claims through the actual run time. This makes daily collection sequential by date/time while keeping a one-minute boundary overlap.

**Storage.**

- `LinkedInFeedCollectionJob` — one job per `(operator, account_username, collection_date)`, with `pending/running/completed/failed`, scheduled/start/finish timestamps, retry error, and collection counts.
- `LinkedInFeedPost` — canonical post record keyed by activity URN when available and a content hash fallback. Stores author metadata, an exact post permalink or activity-URN feed-update fallback, post text, raw extraction payload, and first/last seen timestamps. New URL-less cards are discarded before persistence; legacy URL-less rows remain for history but are excluded from analysis and alerting. The raw payload retains candidate anchor links so permalink selector drift can be diagnosed later.
- `LinkedInFeedObservation` — per-sender visibility record keyed by `(post, operator, account_username)` with first/last seen timestamps and `seen_count`.

The same post may appear in several sender feeds, so analysis should happen at the post level while response context can inspect observations to see which sender accounts saw it.

**Collection limits.** The date/time cutoff is the primary stop rule. `LINKEDIN_FEED_COLLECTION_MAX_POSTS` caps total extracted posts per run. `LINKEDIN_FEED_COLLECTION_STOP_AFTER_SEEN` remains a safety stop when LinkedIn returns unparseable or non-chronological feed items and the sender keeps re-encountering already-observed posts. `LINKEDIN_FEED_COLLECTION_SCROLL_PAUSE_SECONDS` controls the wait between scrolls.

**Analyzer.** `manage.py analyze_linkedin_feed` has two modes and does not call an LLM. Export mode selects resolvable posts with `analyzed_at IS NULL`, newest first, and writes every matching row to a JSON review queue for Codex (`--output`, `--since-days`, `--reanalyze`; `--limit` is only an optional manual/debug cap). Apply mode reads Codex-produced decision JSON (`--apply-json`) and saves `analyzed_at`, `intent` (`none/low/medium/high/urgent`), `audience` (`csp/advisor_partner/assessor/channel/other/not_relevant`), `topics`, `relevance_reason`, `suggested_action`, and `raw_analysis` onto `LinkedInFeedPost`. High/urgent posts in CSP/advisor/assessor/channel buckets post to `SLACK_HIGH_SIGNAL_URL` unless `--no-slack` is passed; successful alerts stamp `slack_notified_at`. Legacy URL-less rows are excluded as alert candidates and related grouped sightings. Alert formatting starts with the localized post date, uses a header block for the author, and ends with side-by-side Open and Comment actions. The Codex review instructions explicitly include: people who want a GRC automation tool, FedRAMP tool, FedRAMP 20x tool, CMMC/FedRAMP/GRC help, or want to work as / find a GRC, FedRAMP, CMMC, 3PAO, assessor, advisor, channel, or partner resource. A Pete Strouse-style FedRAMP advisory/partner opportunity is high-intent.

## Configuration

- **`.env`** (project root) — `DATABASE_URL` (required for non-test runtimes), `LLM_API_KEY` (required), `AI_MODEL` (required), `LLM_API_BASE` (optional). For Docker, pass via `docker run -e`.
- **CRM Sheets** — `GOOGLE_SHEETS_ID` and `GOOGLE_SHEETS_CREDENTIALS_PATH` are required by the Actions and Active-Accounts-scoped People publishers. `preview_crm_v2` does not require the CRM workbook; configured Sales Motion input remains separate. `GOOGLE_SHEETS_TAB_NAME` remains only for the legacy all-Leads exporter; the canonical People view is explicitly named. `SALES_MOTION_VERSIONS_GOOGLE_SHEETS_ID` identifies the separate read-only Sales Motion workbook and must never be used as the CRM write target.
- **Meeting context** — `GRANOLA_API_KEY` enables primary Granola sync; `GRANOLA_API_BASE` and `GRANOLA_HTTP_TIMEOUT_SECONDS` control its read-only client. A missing or unavailable key leaves cached/stored Gemini as fallback and does not widen action eligibility.
- **`conf.py` schedule** — `ACTIVE_START_HOUR` (9), `ACTIVE_END_HOUR` (17), `ACTIVE_TIMEZONE` ("America/Toronto"), `REST_DAYS` ((5, 6) = Sat+Sun). Daemon sleeps outside this window.
- **`conf.py` profile discovery** — `ENABLE_PROFILE_DISCOVERY` (default `false`), `DISCOVERY_DAILY_LIMIT` (25), `DISCOVERY_VISIT_SCORE_THRESHOLD` (70), and hard card/section/scroll/profile-recommendation/profile-visit/consecutive-no-match/run-time caps. On weekdays discovery is a fallback only after the daemon closes its connect lane for the day, connect tasks are scheduled beyond the local day, or no connectable work remains. Self-rescheduling empty connect tasks and their synthetic pacing catch-up do not block that handoff; real connectable work retains priority. Rest days are unrestricted. Daily boundaries use `ACTIVE_TIMEZONE`; there are no discovery start/end hours.
- **`conf.py` realtime** — `ENABLE_REALTIME_LISTENER` (default `false`), `LISTENER_CDP_PORT` (default 9222, localhost-only), `LISTENER_PUMP_SLICE_SECONDS` (30), `LISTENER_ACTIVE_START_HOUR` (0), `LISTENER_ACTIVE_END_HOUR` (24), `LISTENER_REST_DAYS` (empty).
- **`conf.py` feed collection** — `ENABLE_LINKEDIN_FEED_COLLECTOR` (default `false`), `LINKEDIN_FEED_COLLECTION_HOUR` (17), `LINKEDIN_FEED_COLLECTION_MINUTE` (0), `LINKEDIN_FEED_COLLECTION_TIMEZONE` ("America/Toronto"), `LINKEDIN_FEED_COLLECTION_RETRY_MINUTES` (60), `LINKEDIN_FEED_COLLECTION_CUTOFF_OVERLAP_MINUTES` (1), `LINKEDIN_FEED_COLLECTION_MAX_POSTS` (200), `LINKEDIN_FEED_COLLECTION_STOP_AFTER_SEEN` (15), `LINKEDIN_FEED_COLLECTION_SCROLL_PAUSE_SECONDS` (2).
- **`conf.py` node monitoring** — `ENABLE_NODE_MONITOR` (default `true`), `MONITOR_INTERVAL_SECONDS` (300), `PEER_STALE_MINUTES` (15), `DEGRADED_REALERT_HOURS` (6), `TASK_FAILURE_STREAK_THRESHOLD` (5), `EXPECTED_OUTBOUND_SENDERS` (empty → infer), `SENDER_ACTIVITY_GRACE_MINUTES` (60), `SENDER_ACTIVITY_STALE_MINUTES` (90).
- **`conf.py:CAMPAIGN_CONFIG`** — `min_ready_to_connect_prob` (0.9), `min_positive_pool_prob` (0.20), `connect_delay_seconds` (10), `connect_no_candidate_delay_seconds` (300), `check_pending_recheck_after_hours` (24), `check_pending_jitter_factor` (0.2), `qualification_n_mc_samples` (100), `enrich_min_interval` (1), `min_action_interval` (120), `embedding_model` ("BAAI/bge-small-en-v1.5").
- **Prompt templates** (at `linkedin/templates/prompts/`) — `qualify_lead.j2` (temp 0.7), `search_keywords.j2` (temp 0.9), `follow_up_agent.j2`.
- **`requirements/`** — `base.txt`, `local.txt`, `production.txt`, `crm.txt` (empty — DjangoCRM installed via `--no-deps`).

## Docker

Base image: `mcr.microsoft.com/playwright/python:v1.55.0-noble`. VNC on port 5900. `BUILD_ENV` arg selects requirements. Dockerfile at `compose/linkedin/Dockerfile`. Install: uv pip → DjangoCRM `--no-deps` → requirements → Playwright chromium.

Self-hosted Postgres testing is separate from the app container: `compose/selfhost-postgres.yml` runs Postgres 17 on `127.0.0.1:55432` with SSL enabled by default, using ignored local secrets generated by `make selfhost-db-prepare`. A public shared host sets `SELFHOST_POSTGRES_BIND=0.0.0.0` and `SELFHOST_POSTGRES_PORT=5432`, optionally persisted in ignored `compose/.env`, and still needs any NAT router/firewall to forward inbound TCP `5432` to the Docker host. `make selfhost-db-restore-copy` dumps the current `.env` `DATABASE_URL` and restores it into the local Docker DB with a localhost target guard; when local Postgres client tools are missing, the restore script uses the running Postgres container's clients. This is a staging path for migrating from Neon to one shared self-hosted Postgres; production cutover still requires stopping all daemons, taking a final dump, restoring on the central host, and updating every `DATABASE_URL`.

## CI/CD

- `tests.yml` — pytest in Docker on push to `master` and PRs.
- `deploy.yml` — Tests → build + push to `ghcr.io/eracle/openoutreach`. Tags: `latest`, `sha-<commit>`, semver.

## Dependencies

`requirements/` files. DjangoCRM's `mysqlclient` excluded via `--no-deps`. `uv pip install` for fast installs.

The legacy unbound white-label path uses four canonical `Lead.icp` values across CSV normalization, LinkedIn templates, Gmail templates, and the Arian/Chuka tabs: `White Label Product/Executive`, `White Label Partnerships`, `White Label Delivery`, and `White Label Champions`. Sender JSON copy is populated for Arian and Chuka only, champion rows use an introduction/routing ask, and each LinkedIn connection-note bucket carries two short variants for within-sender message testing. A version-bound white-label campaign instead needs explicit audiences and routes in its published General program.

A1 FedRAMP Ready outreach uses the canonical `Lead.icp` value `Rev5 Ready`. CSV aliases normalize into that value, while Arian and Chuka route LinkedIn and post-accept Gmail copy around carrying Ready work forward after the July 28, 2026 transition to legacy status.

Stage-aware direct-buyer outreach uses four additional composite `Lead.icp` values without a schema migration: `20x Initial Implementation`, `Active FedRAMP Path`, `FedRAMP Mature`, and `CSP Stage Verify`. Together with `Rev5 Ready`, these route current Arian/Chuka LinkedIn and Gmail copy through the existing one-key template path. CSV normalization collapses Agency/FedRAMP In Process into `Active FedRAMP Path`, certified or mature programs into `FedRAMP Mature`, and unverified federal portfolios into `CSP Stage Verify`; the last bucket asks for the owner or exact stage rather than asserting one.

The legacy unbound investor-channel path uses two canonical `Lead.icp` values across CSV normalization, LinkedIn templates, Gmail templates, and the existing sender tabs: `Investor / Portfolio Ops` and `Accelerator / Ecosystem`. The former routes investor-platform and portfolio-support contacts; the latter routes private cohort and startup-program operators. Arian and Chuka carry that JSON copy. A version-bound campaign instead publishes explicit General audiences; inbox classification remains unchanged.

Core: `playwright`, `playwright-stealth`, `Django`, `django-crm-admin`, `pandas`, `langchain`/`langchain-openai`, `jinja2`, `pydantic`, `jsonpath-ng`, `tendo`, `termcolor`, `tenacity`, `requests`
ML: `scikit-learn`, `numpy`, `fastembed`, `joblib`

### Database dependency and worker recovery

`linkedin/database_health.py` opens separate bounded read-only PostgreSQL connections and runs only `SELECT 1`. The supervisor requires three successful samples 30 seconds apart before crash replacement; a failure resets the streak. Routine code/restart control polls use one fresh SQL check and enter the same stability wait only after failure. Existing healthy children remain alive. The independent stop watchdog can interrupt the wait, and recovery waits never run inside sender-control transactions. Once connectivity is stable the existing guarded launch/recovery paths resume, without altering Tasks, delivery receipts or sender flags.

`scripts/check_database_health.py` provides three fresh SQL checks to the Windows Boundera Status collector independently of worker lifetime. It emits categorical outcomes only. The status service displays this database dependency separately and holds dependent repair/rerun attempts while checks are failed, stale or unavailable.
