# Contextual CRM review prompts

Use an authorized OpenOutreach checkout with its existing database, Google Sheets,
Arian Gmail and Granola credentials. Use the checkout-relative virtualenv
(`.venv/Scripts/python.exe` on Windows; `.venv/bin/python` elsewhere).
Credentials, transcripts and private receipts never belong in Git.

Apply `docs/review-completion-policy.md` to all three reviews. It supersedes
blanket historical completion gates in older saved prompts: finish verified
current work with advisory holds, preserve historical uncertainty and its
watermark, and require a fresh receipt plus locked readback before success.
Use `crm.review_receipt.review_checkpoint` at the start and at source phase
checkpoints, including during paced full-thread reads. Use
`crm.review_receipt.complete_with_holds` to build the terminal receipt after
all current completion checks pass. Use the helpers from the receiving
checkout on every run.
Use `crm.review_readback.verify_native_readback` for native preflight and both
post-write comparisons, with the scoped `ValueEdit` plan described in
`docs/review-completion-policy.md`. Do not regenerate the old raw native equality
check or globally discard link formatting. A submitted write with an unexplained
mismatch remains blocked and requires read-only reconciliation, never replay.

Read the canonical skills directly from this checkout before these reviews:
`skills/openoutreach-google-sheets/SKILL.md`, `skills/gmail-read/SKILL.md`,
`skills/gmail-oauth/SKILL.md` and `skills/granola-read/SKILL.md`.
These files travel with Git; a separate personal skill installation is not
required to read them. Keep one maintained copy in the repo. Any personal
discovery entry should link to the repo folder rather than duplicate it.
If a required file is missing, safely update the checkout before recreating it.

## Actions

> Read `docs/actions-workflow.md` and run one complete contextual Actions review.
> Review stored LinkedIn, live Arian Gmail including Sent, and Granola meetings
> with full transcripts; use relevant stored Gemini notes only as dated supporting
> evidence. Discover the last 14 days, extend over a missed interval, and recheck
> every open item, every manual Active Account, and older relevant meeting
> commitments regardless of age. If a prior receipt reports Gmail History 404s,
> start with fresh discovery including Sent and use the Actions runbook's exact
> message/thread recovery and aggregate skip report. Fetch the required Gmail
> threads for all three reviews through the runbook's paced `iter_review_threads`
> helper and save completed reads as they arrive. Verify every required thread
> before declaring Gmail coverage complete. Hold decisions with missing evidence
> and advance the watermark only after completing all three reviews and verification.
> Before creating or retaining rows, exclude
> Closed Won and Closed Lost companies across all action types. Determine this
> from explicit user direction, recorded stages and clear dated LinkedIn/email/
> meeting context, including companies outside Active Accounts or with stale
> stages. Verify the account and relationship, check later reopening evidence,
> and record the closure basis. Archive excluded rows with their operator notes/IDs;
> exclusion does not mean their obligations were fulfilled. Do not regenerate
> customer-support or nurture actions for closed accounts or change account/CRM
> stages. Hold ambiguous closure matches for review.
> Include both work Arian owes and justified
> relationship follow-ups inside or outside Active Accounts: requested material
> already delivered, stakeholder/proposal reviews, agreed reconnects, and evaluation
> check-ins. Require a concrete engagement signal, outcome, last actual touch and
> timing rationale; ordinary unanswered cold outreach is not an action. Honor
> promised windows, absence and booked meetings. Clearly label any recommended
> review date as suggested, keep it stable between runs, and never turn a completed
> delivery or decline into an outstanding obligation. Avoid repeated nudges and
> preserve operator deferrals. Retain named-contact redirects and accepted direct
> outreach steps even if the referrer declines an introduction; verify the target
> and prior outreach without asking the referrer again. Write concise Next action, Status, Next review,
> Last touch and Context cells, retaining detailed evidence privately/in hidden cells.
> Rank and sort whole rows in the runbook's fixed order. First by relationship:
> buyer rows (the company is buying, or the contact is one degree from a
> specific real buyer opportunity) always rank above potential-partner rows,
> which rank above unqualified rows. Then order buyer rows by sales-cycle stage,
> closest to close first (Procurement/Legal down to Prospecting), using the
> manual Active Accounts Stage or the evidence-backed contextual stage when it
> lags or the account is outside the ledger. Only inside the same group and
> stage weigh urgency/blockers, verified deal size, buyer engagement and
> actionability; urgency never lifts a partner row over a buyer row. Record the
> group, stage used and their basis. Treat missing value as unknown and distinguish
> quotes/options from committed revenue; never infer value from company size.
> For Partnership accounts, follow docs/partnership-workflow.md: judge actual
> referrals, enablement and joint-work commitments independently of buyer stages.
> Keep referred buyers separate and never count expected referrals as revenue.
> Keep future dates/statuses intact. Save the rank and rationale in hidden
> Evidence and a managed Context cell note, preserving operator notes and stable
> order for ties. Highest priority does not automatically mean contact today.
> Join verified identities and reconcile specific requests chronologically across
> all channels. Update only the existing Actions tab (formerly Followups), retain
> its native sheet ID, hidden Followup IDs, user-set values, cell notes and formatting, and
> include readable saved ICP labels or clearly marked suggestions.
> Keep one row per verified company/account: never add a new row for a company
> that already has one. Put every open item for that company, including items
> for different people there, inside its existing row as numbered actions with
> matching per-item type/status/review date/last touch/context, naming the
> person on each item. Preserve all item UUIDs, contact identities, evidence,
> links and operator notes in hidden action_items. Match companies on verified
> account evidence, never a similar name or shared mail domain; a row without a
> verified company stays one row per verified person. People stay separate
> identities inside the row. Keep one canonical row UUID and archive absorbed
> row IDs as merged into the company row, not completed; never recreate them.
> Rank the grouped row by its leading eligible item without accelerating future
> items. Verify all original items survive once and rerun the duplicate check.
> Read the live header row first and locate every column by its exact header on
> each run; the user rearranges columns, so never read or write by a remembered
> letter, and stop if a required header is missing or duplicated.
> Next review, Last touch and Email / meeting are hidden by the user but still
> maintained: keep filling them and never change which columns are hidden.
> Exclude vendor relationships: decide from the evidence who is selling to whom,
> and create no item for a company or person selling to Boundera, however engaged
> the conversation (replies, calls, demos, quotes). Remove existing vendor rows
> as `excluded: vendor relationship`, not fulfilled, and do not recreate them;
> never keep one as unqualified or low priority. Keep no vendor name list.
> Website resource requests (guide, template or other download forms) are out
> of scope and create no item; eligible open website demo requests stay in at
> automatic High priority, even while identity, company or use case is unverified.
> Always include the exact original submitted email in Person, alongside the
> verified name or an unverified label, and retain it per item in hidden evidence
> and grouped rows. Never guess a replacement address or infer identity from it.
> Preserve verification holds, bounce warnings, waiting states and future dates.
> Archive existing resource-request-only rows as excluded, not fulfilled, and
> do not recreate them.
> Priority, Status and Context are each filled automatically unless the user
> overwrote them; follow the runbook's override section. Compare each cell with
> the value this review last wrote (hidden Evidence `display_baseline`): equal
> means automatic and is refreshed, `Auto` or blank hands it back, anything else
> is the user's and is kept exactly while the automatic value is kept privately.
> Priority is High/Medium/Low and is the first sort key; the automatic tier is
> High for eligible open website demo requests and buyers at Evaluation or later,
> Medium for other buyers, Low for other partners and unqualified rows, and the
> ranking order applies inside a tier. Explicit user Priority overrides still win.
> In Status, `Done` archives the item as operator marked done and removes it,
> `Done 2` or a changed numbered line applies to that item only, `In progress`
> keeps it without extra reminders, `Not relevant` archives it as operator
> dismissed; other text is kept as the user's status. Never recreate those items
> from the same evidence and never treat a user value as evidence of a sent
> message; items first discovered in this run are not covered by an older value.
> A user-written Context is operator notes: keep it verbatim and honor explicit
> instructions in it. The old `My status` and Notes columns no longer exist.
> Skip a row whose cells changed during the run and move complete native rows.
> Save exact completion evidence before removing resolved rows. Recheck live rows/sources,
> take the publisher lock for final writes, and verify by API readback. Report
> meaningful changes, newly actionable follow-ups and incomplete coverage. No sends, drafts, CRM mutations,
> other publishers, workers or schedule changes.

## Active Accounts Next step

> Read `docs/active-account-next-steps-workflow.md` and run one complete review of
> every existing manual Active Accounts row, including unbound rows. Use the
> partnership rules in docs/partnership-workflow.md for Stage Partnership;
> keep partner next steps focused on introductions, enablement and joint work.
> Use the latest dated LinkedIn, Gmail and full meeting context to identify the current
> account-level next move or who we are waiting for. Update only changed cells in
> the unique Next step column, then stably sort complete native account rows by
> their existing Stage using the runbook's dropdown-order rule on every run,
> including when no Next step changes. Then enforce an 84-pixel minimum height
> on every account entry: raise only shorter rows, preserve taller rows, and
> exclude the header and empty rows. Stage values remain manual. Preserve rows,
> IDs, all other cell values (including due dates), Notes, formulas, formatting
> and existing taller row heights by identity; only row order and the authorized
> minimum-height increases may change. Verify the sorted order, stable ties,
> protected cells and each height = max(before height, 84) by API readback.
> Preserve uncertain cells and report holds. Save source-backed decisions and
> verify all changes by API readback.
> No sends, drafts, CRM mutations, other publishers, workers or schedule changes.

## Partnership tracker and referrals

> Read docs/partnership-workflow.md and reconcile Partnerships and Partner
> Referrals from verified dated conversation evidence. Keep operator partner
> statuses and planned dates, existing IDs, manual notes and metric formulas.
> Record delivered introductions once, distinguish buyer referrals from partner
> introductions, and verify qualification and wins against buyer evidence.
> Leave unknown values blank and keep currency totals separate. Update only the
> authorized fields in these two tabs; keep service work separate, preserve all
> other tabs, and verify changes and duplicate checks by API readback. No sends,
> drafts, CRM/campaign writes, new logins, workers or schedule changes.

Add **Preview only; no Sheet writes** to any request for a preview.

## Daily receiving-computer setup

The requested cadence is daily at **09:00 America/Toronto** on the other computer.
The Mac timer stays paused. Pull this change before the next Windows Sheet run:
`run_sync_sheets.ps1` now runs context, People and LinkedIn Pending, without the
retired generated Actions publisher. Its health check covers those three phases,
not the independent Codex reviews. `refresh_crm_v2`, including replacement mode,
refuses the contextual Actions schema; never bypass that refusal.

On the receiving computer, update its existing contextual-review automation
rather than create a duplicate. Use the prompts above sequentially (Actions,
then Next step, then Partnership tracker/referrals) in one daily Codex run,
with quiet unchanged results. Verify the
saved schedule, timezone, project/checkout and connections. If no runner exists,
create it there only when asked to enable it. Pulling Git or running these prompts
once does not install a local schedule. Never enable this Mac as a second runner.

The 2026-11-16 row-height rule must also reach the receiving computer's checkout
and saved automation prompt: after every Stage sort, enforce an 84-pixel floor
on account rows without shrinking taller rows. Updating this Mac's files or
paused automation does not verify that the Windows runner has adopted the rule.

The older `generate_followups` draft queue and `docs/codex-followup-automation.md`
are retired for this workbook. They do not perform these contextual reviews.
