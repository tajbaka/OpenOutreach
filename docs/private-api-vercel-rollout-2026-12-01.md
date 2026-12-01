# Vercel gateway cutover: 2026-12-01

Both production integrations now use the Mac HTTPS gateway. This is a verified
Vercel cutover, not a PostgreSQL network lockdown or a sender rollout.

| Consumer | Live URL | Production deployment | Source |
| --- | --- | --- | --- |
| OpenOutreach Slack relay | https://openoutreach.vercel.app | `dpl_3Y86CpcbnA73JfpsCM2qnSXkRhNp` | `9327947f867966f5479e602c16dd8c3225317a77` |
| Status Checker | https://boundera-status.vercel.app | `dpl_DZZ4UoBNoa6ytR6iX7pDLaX2a3QH` | `8a19e7c2550354707d04447b4475c6d8e5600009` |

The origin is `https://macbook-pro-2.tail4c108a.ts.net`. Its authenticated health
response reports `9327947f867966f5479e602c16dd8c3225317a77+sequence-fix.1`, with
restricted Slack and Status roles. The operator reported the Mac upgrade and
37 checks. Windows independently verified the running release and public
HTTPS checks, but has not obtained the sequence-discovery patch or read the Mac
verification receipt.

## Configuration and verification

- Imported the two Taildrop files into the ignored Windows `secrets/gateway/`
  directory, accessible only to the current Windows user and SYSTEM. No database
  or provider credentials were transferred with these files.
- Installed separate scoped gateway credentials in each Vercel project, marked
  sensitive. Preview and production deployments were tested separately before
  production aliases were promoted. Secrets never appear in this receipt.
- OpenOutreach's new deployment contains the Slack signing secret and its
  Slack/health gateway configuration. Removed project settings `DATABASE_URL`,
  `RB2B_DATABASE_URL`, `RB2B_WEBHOOK_TOKEN`, `SLACK_BOT_TOKEN`, `LLM_API_KEY`,
  `LLM_API_BASE` and `AI_MODEL`. The bot/model credentials remain on the Mac.
- Removed only `OPENOUTREACH_DATABASE_URL` from Status Checker. Its own Neon
  credentials, Slack/Sanity settings, sender filter and other configuration
  were preserved. A read of `/api/status` succeeded with 18 component rows.
- Verified the environment names in the actual staged production deployments,
  not merely the project settings. Verified final production alias IDs and
  unchanged unrelated environment records after promotion.
- Public production health checks traversed Vercel, public HTTPS, the Mac
  process and restricted PostgreSQL roles successfully. Anonymous and
  wrong-scope requests returned 401. Unsigned Slack returned 401 and the retired
  webhook returned 410. Origin Social, RB2B and campaign endpoints returned 404.
- Status Checker's real hosted adapter returned the source heartbeat count,
  null count and timestamp. Source reads before/after the hosted request account
  for normal worker updates and JavaScript's millisecond timestamp precision.
  No monitoring tick, Slack message or real outreach action was triggered.
- A temporary Vercel preview-testing credential for Status was revoked after
  testing. Existing deployment protection was retained. The old OpenOutreach
  deployment URL and `git-main` alias redirect unauthenticated callers to Vercel
  authentication.

The detailed, credential-free check summaries are in the private Windows
receipt `secrets/gateway/windows-vercel-verification-2026-12-01.json`; raw API
responses in that directory may contain secrets and must not be published.

Status validation: 266 tests passed; the TypeScript check passed. The new health
route's five tests passed again after removing an incompatible route option.
The local webpack production build and the actual Vercel Turbopack preview and
production builds passed. OpenOutreach's prior 70 gateway/disposable-PostgreSQL
checks and 173 Slack regression passes remain the source validation; this
cutover made no OpenOutreach application-source changes.

## Deployment ownership and rollback

These releases were deployed independently from `codex/private-api-gateway`.
Neither repository was merged into `main`; sender checkouts, processes and the
Windows Status agent/responder were not changed. No migration was run.
OpenOutreach's Vercel `autoAssignCustomDomains` is now false, so a future `main`
build cannot automatically replace this reviewed production deployment. Keep
manual promotion until the source/worker rollout is separately reviewed.

Previous deployments were preserved:

- OpenOutreach: `dpl_59aRzEDjyWKZ3PcMHRbtFNYryCrj`.
- Status: `dpl_2n3jeXxUWh1mgbjCgeCrVgzyaREQ`.

They retain their historical credentials and SQL behavior. Removing project
settings does not revoke credentials embedded in old deployments. Do not
blindly promote old OpenOutreach: it also contains the retired RB2B receiver.
Any rollback must preserve retirement and be reviewed against the current
database access rules. Do not rotate shared database credentials until every
consumer is accounted for.

## Remaining work on the database Mac

Vercel no longer requires direct PostgreSQL access. PostgreSQL listening,
`pg_hba.conf`, host firewall, router forwarding and Tailscale access rules were
not changed by this rollout. The database is not yet claimed to be restricted
to Tailscale and local access.

Owner policy update, 2026-12-01: every device enrolled in the owner's Tailscale
network may connect to PostgreSQL, including devices added later. Use this
tailnet-wide policy instead of a per-device allowlist. Existing database
authentication remains required; tailnet membership grants network reachability,
not database credentials or additional SQL privileges. Preserve localhost access
and block direct SQL access outside the tailnet. This is the requested policy;
it has not yet been applied or verified on the database host. The later Windows
policy work below implements its Tailscale portion only.

Before narrowing access, verify the actual clients: the two sender computers,
local Social Studio, local administration and any required maintenance jobs.
Use localhost for Mac-local consumers and Tailscale for remote SQL clients;
preserve Mac console recovery. Verify permitted reads
and rejected connections before declaring the restriction complete. Windows SSH
is neither needed nor authorized. No sender restart, migration, campaign/post
mutation or real send is part of those connectivity checks.

Windows currently resolves the gateway hostname to its private Tailscale IP,
where TCP 443 times out. Tests used its public DNS/Funnel addresses with normal
hostname/certificate verification, changing resolution only inside the test
process. Vercel's public HTTPS route succeeds. No hosts-file, Windows DNS or
Tailscale ACL change was made to work around the private HTTPS issue.

No successful signed Slack action was initiated from Windows/Vercel against
real outreach data. Synthetic source tests and the operator's Mac checks cover
that behavior; the live tests here deliberately cover transport, authorization
and reads. Social Studio's separate cloud-approval trust issue remains deferred.

## Windows follow-up: all enrolled devices, 2026-12-01

The saved Tailscale policy now grants `autogroup:member` and `autogroup:tagged`
access to `db-mac-v4` and `db-mac-v6` on TCP 5432. It preserves the six actual host
aliases, tag ownership, empty SSH rules and Mac-only Funnel permission. These
selectors cover member-owned and tagged devices; see the official
[selector reference](https://tailscale.com/docs/reference/targets-and-selectors).
The 12 policy tests were accepted on save. Existing sender/tagged-device SQL
acceptance and unrelated-port/UDP denials remain. The old two arbitrary
"unapproved tailnet IP" tests were replaced with a member-identity test and
external IPv4/IPv6 deny tests: new enrolled devices are now intentionally allowed,
and nonexistent IPv6 addresses cannot stand in for an enrolled identity. These
policy tests do not prove the Mac's LAN/public firewall blocks SQL.

Windows authenticated and read `linkedin_daemonheartbeat` using its existing
database credentials over both the Mac's Tailscale IPv4 and IPv6 addresses, in
read-only transactions. An incorrect password was rejected. TCP 22 and private
443 remained blocked from Windows. Both production Vercel health/authorization
checks passed again after the policy change, including the actual Status adapter.
The private before/applied policy files and SQL verification receipts are in
`secrets/gateway/`. The saved-rule screenshot is in
`artifacts/tailscale-db-access-2026-12-01.jpg`.

**Historical prerequisite, resolved by the authorized restart below.**
At 05:57 UTC, `run_gmail_worker` and `run_email_enrichment` each had an established
PostgreSQL connection to `192.168.18.3`. Their supervisor was PID 31696; the saved
`.env` already names `100.122.253.85`. Arrange a controlled Windows supervisor
restart/reload, accounting for in-flight work and pinned source, and verify that
running clients use Tailscale before the Mac restricts LAN access. No sender
process was restarted or modified during these checks.

PostgreSQL reports the successful Tailscale session as server `172.18.0.2/32`,
client `172.18.0.1/32`. This is consistent with container forwarding/NAT; the Mac
must inspect the actual container/VM/host networking before choosing bind,
firewall and `pg_hba.conf` rules. A PostgreSQL rule that expects original
Tailscale client addresses could lock out working clients without distinguishing
LAN ingress. The updated Mac handoff carries this observation and the Windows
runtime prerequisite.

## Authorized Windows supervisor restart, 2026-12-01

After the owner said to perform the restart, preflight verified zero running or
imminently due tasks for the exact Gmail account's operators (Athena/Chuka/Eddy)
and Chuka's email enrichment, zero active email/drip submissions, and clear
stop/restart flags. The 153 pending Chuka Gmail tasks were scheduled for 14:00
UTC (09:00 Toronto). Historical LinkedIn delivery states were not changed.

The old supervisor's exact process tree and console participants were verified
before delivering Ctrl+C to its console. All six old Python processes exited;
no forced kill or duplicate launch was needed. A hidden replacement console
runs the canonical supervisor from the unchanged `cd9d153` checkout, with
`--no-update --no-install --no-migrate`. Its process environment preserves the
prior settings and credentials, replacing only the DATABASE_URL host with the
already-saved Tailscale address and enabling unbuffered log output. The old
environment was kept in memory only, not serialized into another secret file.

At 06:24 UTC, actual Gmail worker PID 59216 and email-enrichment PID 57124 each
had an established PostgreSQL connection to `100.122.253.85`. The old LAN
connections were gone. Supervisor PID 64140 remains email-only; startup logs
confirm both worker loops are running. A fresh Chuka heartbeat at 06:22:58 UTC
was verified in PostgreSQL and through the production Status adapter. Pending
work counts, sender flags, Git revision and worktree digest matched preflight.
No code update, migration, campaign mutation or manual test send was performed.

The private receipt is `secrets/gateway/windows-supervisor-tailscale-restart.json`.
Private stdout/stderr logs are beside it. PIDs are historical observations, not
instructions for later process termination. Automatic source updates stay
disabled for this running supervisor; retain those flags on future manual
launches until the source rollout is separately reviewed.

Windows is now ready for the Mac's host-side database restriction stage. Other
Mac-local and remote consumers must still be verified there, especially because
container NAT hides the original client addresses from PostgreSQL. After the
Mac's changes, repeat Windows/Vercel connectivity checks before retiring old
Vercel deployments or rotating shared credentials.
