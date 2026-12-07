# Instantly reply copies on the Windows computer

A dedicated notification runner using the existing OpenOutreach Gmail OAuth.
Fetching this branch does not install a task or activate any campaign.

## What it does

- Checks the Instantly API once per minute through Windows Task Scheduler.
  An empty run normally uses two small GET requests (campaign identity and new
  replies), then exits. No browser, AI calls, always-running Python loop, or paid
  Instantly automation is involved. A busy run may take longer and the next
  scheduled invocation is skipped rather than overlapped.
- Watches only `SOC 2 → Federal Revenue | Business Leaders`, campaign
  `ee12bb99-6aca-4135-9e40-1842c6c70fa5`, workspace
  `01d9eb41-e761-4a6e-8c18-bef65716a6d8`, and its six reviewed sender accounts.
  A new campaign or unreviewed sender needs a separately reviewed scope change.
- Sends plain-text copies to **ariant@boundera.io**, using the existing Arian
  Gmail OAuth connection and primary `ariant@boundera.io` sender identity.
  Subjects begin **[Instantly reply]**, followed by the sender name (or email)
  and original subject. It never sends to the prospect or copies original Cc/Bcc.
- Requires an actual received email, the matching campaign/workspace/sending
  account, and a prior campaign-sent message in the same thread addressed to
  that lead. Warmup and unrelated inbound mail fail these checks. Includes both
  positive and negative replies, and later replies within the same thread.
- Excludes Instantly-flagged auto-replies and recognizable delivery notices,
  out-of-office subjects and automated senders. Missing classification or thread
  evidence is held and checked again after ten minutes. Classification is not a
  guarantee that every automated response can be identified.
- Keeps a durable per-message ledger. Interrupted/ambiguous Gmail sends and
  changed or uncertain drafts are held for manual reconciliation, never retried.
  Re-reading Instantly pages does not resend notifications already recorded.
- Starts with replies received after Windows initialization. Does not send a
  historical backlog. Catches up after downtime, with a 15-minute overlapping
  scan and an extra daily one-day scan for delayed API indexing.

The original message remains untouched, so Instantly's reply tracking continues.
This does not activate, pause or edit the campaign, refresh any OpenOutreach
sender, change Reply-To, or install mailbox forwarding rules.

## Limits to understand

This is a notification copy, not an interactive prospect reply thread. Reply to
the prospect using the original sending mailbox. Replying to the notification
itself would send to yourself. Attachments are named in the copy but remain in
the original mailbox; HTML is converted to text so tracking images are not loaded.

Delivery timing is the polling interval **plus Instantly's ingestion delay**,
API throttling and any backlog. It is not guaranteed instant. The script handles
at most 20 queued notifications per run and paces Instantly requests below 20/min.
An unexpected provider field/permission change fails closed and needs review.
Review status/logs periodically; there is no separate outage alert channel.

The task runs as the current Windows user while signed in, **including while the
screen is locked**. It does not run after signing out or before signing in after
a reboot. If unattended signed-out operation is required, configure the same task
in Task Scheduler using the account's normal password-backed logon, enter the
password locally, and verify API access under that identity. Do not place a
Windows password in files, shell commands, chat, or the bundle.

## Fetch and prerequisites

1. From the existing Windows OpenOutreach checkout, fetch the branch into a
   separate worktree. Keep the running checkout on its existing branch:

   ```powershell
   git fetch origin codex/instantly-reply-forwarder
   git worktree add --detach ../OpenOutreach-instantly-replies origin/codex/instantly-reply-forwarder
   ```

   If that worktree already exists, inspect its branch/commit and local changes
   before reusing it. Do not overwrite it or force-reset anything. The runner is
   in `../OpenOutreach-instantly-replies/scripts/instantly_reply_forwarder/`.
   Keep this worktree at its installed commit while the task is enabled. Updating
   the runner is a separate reviewed change. The `--repo` argument and installer
   `-RepoRoot` point to the original checkout with the credentials and venv;
   they do not point to the new code worktree. Do not merge this branch into the
   live checkout merely to install the runner.
2. Use that checkout's existing `.venv/Scripts/python.exe` and dependencies.
   The runner imports `requests`, `python-dotenv`, and the existing
   `gmail.client.GmailClient`. Do not make a new OAuth integration or modify the
   campaign worker to support this script.
3. That computer must already have Arian's working token at
   `data/gmail/arian_boundera-token.json` and `INSTANTLY_API_KEY` in its existing
   `.env` (or process environment). The required Instantly access is campaigns
   read and emails read. Reuse the existing key, do not create another or expand
   permissions. The branch contains **no secrets or OAuth tokens**.
   If the key exists only on the Mac, copy it through an approved private channel
   into the Windows `.env`, without printing it or pasting it into a prompt.
4. Keep this runner enabled on **one computer only**. State is local and bound to
   its hostname. If moving hosts later, stop the old task and reconcile/transfer
   the ledger deliberately; never initialize a second independent runner.

## Installation commands

Run PowerShell from the existing OpenOutreach checkout. Do not bypass a local
security policy if execution is denied; report the precise restriction.

```powershell
$repo = (Get-Location).Path
$bundle = Join-Path (Split-Path -Parent $repo) 'OpenOutreach-instantly-replies\scripts\instantly_reply_forwarder'
$python = Join-Path $repo '.venv\Scripts\python.exe'
$script = Join-Path $bundle 'instantly_reply_forwarder.py'
$env:PYTHONUTF8 = '1'

# Offline tests. No external requests, drafts, sends or campaign changes.
& $python -m unittest discover -s $bundle -p 'test_*.py' -v
if ($LASTEXITCODE -ne 0) { throw 'Tests failed' }

# Fresh API/auth checks only; existing Gmail token refresh is permitted.
& $python $script preflight --repo $repo
if ($LASTEXITCODE -ne 0) { throw 'Preflight failed' }

# Run exactly once on a new installation. Do not reset an existing baseline.
& $python $script initialize --repo $repo
if ($LASTEXITCODE -ne 0) { throw 'Initialization failed; inspect existing state' }

# No draft creation or sending; reports eligible/held/skipped counts only.
& $python $script preview --repo $repo
if ($LASTEXITCODE -ne 0) { throw 'Preview failed' }

# One explicitly labeled internal test, to ariant@boundera.io only.
& $python $script test-send --repo $repo
if ($LASTEXITCODE -ne 0) { throw 'Test needs reconciliation; do not retry the send' }

# Inspect test receipt and confirm its message is visible in the recipient Inbox.
& $python $script status --repo $repo

# Register the new task after the checks above; never overwrites an existing task.
& (Join-Path $bundle 'install-task.ps1') -RepoRoot $repo
```

If initialization or the task already exists, inspect current state and the task
instead of replaying setup. `test-send` deduplicates through a fixed test ID, but
an uncertain attempt still requires read-only reconciliation, not a new attempt.

After the scheduled run completes, inspect:

```powershell
Get-ScheduledTask -TaskName 'OpenOutreach Instantly Reply Copies'
Get-ScheduledTaskInfo -TaskName 'OpenOutreach Instantly Reply Copies'
Get-Content -LiteralPath (Join-Path $repo 'local_notes\instantly-reply-forwarder\runs.log') -Tail 5
& $python $script status --repo $repo
```

Verify the exact task action/path, current user, one-minute indefinite repetition,
logon trigger, and IgnoreNew multiple-instance policy. `LastTaskResult=0` plus a
fresh `last_success` means the poll completed. Result 1 is a failure; result 2
means submission/draft holds need review. `pending` rows with a reason are read or
classification holds, not notification successes. A running-task result is not a
failure; wait for completion before evaluating it. Read back the setup test's
exact Gmail ID and SENT label; also check Inbox presence. SENT alone does not prove
inbox placement, user receipt, or an end-to-end prospect reply.

## State, diagnostics and pausing

All runtime files are under `local_notes/instantly-reply-forwarder/`:

- `state.sqlite3` (plus possible SQLite WAL/SHM): baseline, cursor, message IDs,
  draft/Sent receipts, hashes and holds. **Preserve this ledger.** Back up with
  SQLite's backup API or while the task is stopped, including an orderly database
  close. Do not delete, recreate or edit it to force a retry.
- `runs.log` and `runs.log.1`: bounded logs with status counts and sanitized error
  categories. No body text, tokens or authorization headers are logged.
- `scheduled-task.xml`: task definition read back after registration. No secrets.
- `runner.lock`: OS lock; closing or terminating the process releases it. Do not
  delete a lock file while a process is using it.

To pause, disable only the dedicated task:

```powershell
Disable-ScheduledTask -TaskName 'OpenOutreach Instantly Reply Copies'
```

This prevents future starts; an already-running invocation may finish. If an
immediate stop is necessary, stop that exact task too, then reconcile any held
send before resuming. Leave all OpenOutreach sender/daemon/CRM tasks alone.

If a submission is `uncertain`, `sending` or `sent_unverified`, inspect Gmail
read-only using the recorded Gmail ID or deterministic RFC Message-ID and the
expected subject, recipient, body hash and time. Confirmed Sent evidence may
settle the receipt; absence from a search alone is not permission to resend.
`preparing`, `draft_ready` and `draft_hold` also require review of the saved draft
before any further mutation. There is intentionally no reset/retry command.

## Verification

Run the offline test suite before installation. The live `preflight` command
checks campaign identity, sender membership, campaign/email read access, Gmail
profile and send-as identity without creating drafts or sending messages. The
installer requires a confirmed setup-test receipt and reads back the scheduled
task. Verify Windows execution, Inbox placement and the first actual reply
separately; none is proven by a successful preflight or a Git commit.

Record machine-specific validation and installation receipts in ignored
`local_notes/operations-log.md` and `outputs/`, rather than editing this README.

Reference documentation:

- [Instantly API schema](https://api.instantly.ai/openapi/api_v2.json)
- [Instantly email schema](https://developer.instantly.ai/api-reference/schemas/email)
- [Windows scheduled triggers](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtasktrigger)
- [Windows scheduled task principals](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtaskprincipal)
