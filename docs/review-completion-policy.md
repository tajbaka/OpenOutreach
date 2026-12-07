# Current review completion and advisory holds

User policy, 2026-11-22: uncertainty about a historical item is an item-level
hold, not automatically a blocker for the entire Actions, Active Accounts and
Partnerships/Referrals run. This policy supersedes older wording that makes any
unresolved historical outcome prevent operational completion.

## Unavailable exact references and recovery permissions (2026-11-23)

An exact required Gmail History reference returning 404 is a source limitation
for the decisions depending on that reference. After complete fresh discovery,
call `recover_history_additions` with an explicit `unavailable_required=[]` list.
The helper checks the exact thread too, returns its available full messages for
review, and records each unavailable required reference in that private list.
Preserve the affected item and existing decision; never infer fulfillment,
deletion, irrelevance or identity. Keep these holds separate from optional
`gmail_history_skipped`, with aggregate counts and reasons in the receipt.
Review all returned available messages and finish independent work. Authentication,
quota, service errors, invalid mailbox/ID matches and incomplete discovery remain
real blockers. Required-reference holds do not advance the full-review watermark.
For current completion, `actionable_pending=0` means no unheld eligible work is
left; report unavailable held decisions separately, not as completed decisions.

The recovery launcher's fresh automation-idle attestation plus its exclusive
responder ownership and the canonical publisher lock are the concurrency gates.
Do not require system-wide `Get-CimInstance Win32_Process` enumeration. A denied
optional process query does not establish an active competing review; actual
evidence of an active owner still stops duplicate execution. Final locked precheck,
operator-edit reconciliation and readback remain mandatory.

The canonical `crm_refresh_lock` retries typed connection timeouts only before
requesting the publisher lock, using three attempts with 5/15-second waits and
a dedicated connection timeout capped at 10 seconds. It records aggregate retry
progress without source or connection details. Lock SQL, contention, protected
work and release never retry. Exhaustion remains a shared failure; a disconnect
after acquisition still requires fresh locked reconciliation without write
replay. Final source and native preflight must remain inside the acquired lock,
after any connection wait, and completion still requires all checks below.

Do not open a previous sandbox session's temporary transcript cache. Fetch needed
exact transcripts again through the existing authorized Granola helper into a new
private temporary directory writable by this worker. Never copy a denied cache
through host tools or another agent. Unavailable historical transcripts become
explicit affected-item holds; unread available relevant transcripts must still be
reviewed. An unchanged discovery index alone does not prove transcript review.
Continue productive source review in checkpointed segments when needed.

Perform fresh discovery, read every available required source, review current
items and finish all independent authorized work. Preserve uncertain identities,
unverified fulfillment, missing original recordings and historical provenance in
a private advisory ledger. Each held item needs its evidence, reason and next
investigation action. Do not invent a match, mark an obligation fulfilled, or
write an uncertain decision to the sheets. Revisit a hold when relevant evidence
changes; unchanged historical uncertainty does not require repeating the whole
backlog or asking the user to approve an otherwise safe run.

Actual shared failures still block completion: failed required discovery/read,
unread available required material, unprocessed actionable work, unsafe concurrent
edits, failed sheet verification, or an uncertain write. A missing historical
recording with a recorded hold is distinct from skipping an available transcript.

## Native readback of planned value edits

Use `crm.review_readback.verify_native_readback` in the same-run runner for the
preflight comparison and both post-write comparisons. Build the expected six-tab
snapshot independently from the approved requests, including native row moves,
deletions and authorized height changes. Never build it from observed readback.
The helper preserves native fields and excludes only CellData's derived
`formattedValue`, `effectiveValue`, `effectiveFormat` and `hyperlink` fields.

Before submission, save a `ValueEdit` for each planned value write, with the
original cell preimage and the exact new `userEnteredValue`. Resolve final
zero-based sheet/row/column coordinates by stable row identity after all planned
moves/deletions; coalesce repeated writes to the same surviving cell. Do not
include absorbed/deleted rows. The helper checks that these coordinates and
values match the expected snapshot. Identity and item-conservation checks remain
mandatory and separate; this helper does not establish write authorization.

The only allowed representation changes are:

- An explicitly written `{"stringValue": ""}` may be absent in readback.
  Zero, false, whitespace and formulas returning empty remain distinct.
- Set `replace_literal_link=True` only when the reviewed value edit intentionally
  replaces a whole-cell literal URL with another literal URL or a multiline list
  of URLs. Inspect its preimage and preserve the old evidence in the private
  plan. If the old displayed URL and target disagree, independently verify the
  intended replacement before opting in; do not guess which old value is right.
  The helper requires unchanged non-link formatting and derives the new link
  target from the planned literal text. A single URL must link exactly to itself;
  a multiline list must lose the old whole-cell target. Custom display labels,
  formulas and rich-text runs cannot use this normalization. Every untouched
  link remains exact. A different, missing or stale single-URL target blocks.

For example, inside the existing publisher lock, after source preflight:

```python
from crm.review_readback import ValueEdit, verify_native_readback

# final_value_edits was saved with the reviewed plan before submission.
# Each entry has sheet_id, row_index, column_index, before, value and optional
# replace_literal_link. Coordinates follow stable identities, not old positions.
edits = [ValueEdit(**entry) for entry in final_value_edits]
verify_native_readback(before_native, live_preflight)  # No normalization here.
# Submit the approved requests once, using the existing submission ledger.
normalizations = verify_native_readback(expected_native, first_readback, value_edits=edits)
verify_native_readback(expected_native, final_readback, value_edits=edits)
# Save normalizations as aggregate counts in the private verification evidence.
```

No exception permits ignoring other values, IDs, notes, validation, formatting,
row properties or workbook structure. Do not replace the expected link with an
arbitrary observed target. The helper returns counts, not `passed` or completion
flags. Keep source, lock, protected-data, stage-sort, height, duplicate and item
conservation checks. An unexplained mismatch after submission remains blocked:
preserve the failed receipt and reconcile by fresh locked reads without replay.

Recurrence investigation (2026-12-01): the November receipt-builder fix was
deployed and five subsequent scheduled receipts completed with holds. The next
manual review, after the company-row runbook change, blocked on two omitted
empty strings and three value-driven link changes. A later read-only
reconciliation passed without another write. The one-run reconciliation did not
install a shared comparator; this helper and its mandatory runner instructions
address that separate failure mechanism. Tests and saved-artifact replay do not
prove future adoption: verify the next scheduled runner uses the helper and
produces a fresh locked six-tab receipt with all current-work checks passed.

## Scheduled receipt lifecycle

Save the new run's receipt at launch and throughout source review. Use
`crm.review_receipt.review_checkpoint(receipt, phase=...)` at checkpoints.
The receipt keeps `status="in_progress"` and `completed_at=null` during discovery,
paced retrieval and other unfinished work. Put the milestone in
`checkpoint_phase` and include the aggregate required and verified source
counts as reads progress. Record actual failures with a blocked receipt.

After current work is complete, acquire the existing publisher lock, reconcile
all six tabs and verify protected data, IDs, sorting and row heights. Save a NEW
receipt using actual timestamps. Never rewrite an old blocked receipt as success.
For a completed run retaining uncertainty, use the shared builder:

```python
from crm.review_receipt import complete_with_holds

receipt = complete_with_holds(
    receipt,
    checks=completion_checks,
    verification=locked_readback_results,
    historical_holds=advisory_ledger["holds_count"],
    historical_outcomes=advisory_ledger["historical_outcomes_count"],
    unavailable_required_references=len(unavailable_required),
)
# Save the returned receipt to this run's private receipt.json.
```

Supply the actual recorded results. The readback results must confirm
`publisher_lock_held`, `passed` and `all_six_tabs_verified`. The generated
fields include:

```json
{
  "status": "completed_with_holds",
  "completion_scope": "available_current_evidence",
  "current_review_complete": true,
  "full_review_complete": false,
  "completion_checks": {
    "fresh_discovery_complete": true,
    "available_sources_reviewed": true,
    "independent_work_complete": true,
    "locked_readback_verified": true,
    "actionable_pending": 0,
    "uncertain_writes": 0,
    "blocking_failures": 0
  },
  "advisories": {
    "retained": true,
    "holds": 12,
    "historical_holds": 9,
    "historical_outcomes": 28,
    "unavailable_required_references": 3
  }
}
```

Calculate the counts from this run's saved evidence. The monitor requires
`advisories.holds`, the sum of historical holds and unavailable required
references. Historical outcomes and optional Gmail History skips are separate.
Include started_at, completed_at, the private advisory evidence path, source
coverage and normal write/readback evidence. Set current_review_complete only
after the checks actually pass. Report operational completion and advisory counts
separately. full_review_complete and the full historical watermark remain false/
unchanged until that historical scope is truly resolved. The latest verified
operational receipt can checkpoint current discovery without declaring historical
holds resolved. No daemon, sender, campaign or database changes are authorized.
