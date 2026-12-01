# Mac handoff: Slack and optional Status Checker only

Update 2026-12-01: the operator reports the Mac upgrade complete, and Windows
has now verified and promoted both Vercel integrations. Do not repeat the
installation or recreate credentials. See `docs/private-api-vercel-rollout-2026-12-01.md`
for the live deployment IDs, checks and remaining database-network work. The
installation steps below remain reference material for a fresh host only.

Database access update, 2026-12-01: Windows saved and read back a Tailscale grant
from `autogroup:member` and `autogroup:tagged` to the database Mac's IPv4/IPv6
addresses on TCP 5432 only. This implements the owner's all-enrolled-devices
policy, including future devices, without a per-device allowlist. The 12 policy
tests were accepted; SSH rules and the Mac-only Funnel permission were preserved.
Windows authenticated read-only SQL checks passed over both Tailscale address
families; a deliberately incorrect DB password was rejected. Preserve database
credential checks and local Mac access when restricting other network paths.

**Windows prerequisite completed at 06:24 UTC, 2026-12-01.** The owner explicitly
authorized the controlled Windows restart after the old LAN connections were
identified. The old supervisor and its owned workers exited through the normal
Ctrl+C shutdown path. The replacement uses the same `cd9d153` source with
`--no-update --no-install --no-migrate` and remains email-only. Its actual Gmail
and enrichment workers have established connections to `100.122.253.85`; no old
LAN SQL connection remains. Passwords, sender controls, pending-work counts and
source/worktree were preserved. The fresh heartbeat also passed readback through
production Status Checker. See `docs/private-api-mac-lockdown-handoff.md` for the
next Mac stage. The Mac must still verify its other clients before restricting
their existing routes.

The Windows Tailscale SQL session reports PostgreSQL server `172.18.0.2/32` and
client `172.18.0.1/32`, consistent with container forwarding/NAT. Inspect the Mac's
actual container/VM port publication and firewall path; do not assume PostgreSQL
sees original `100.x`/Tailscale IPv6 client addresses or blindly restrict
`pg_hba.conf` to those ranges. The host must distinguish Tailscale from LAN/public
ingress before forwarding. Database-host restrictions remain unapplied here.

Use the latest reviewed commit on `codex/private-api-gateway` in a separate
release directory. Read `docs/private-api-gateway.md`. This supersedes the
Slack-only a52381b handoff and the discarded three-consumer 50d35d8 handoff.

**Social Studio was removed from Vercel and its gateway integration is discarded
at the owner's request. Do not install a Social endpoint, create its role/key,
change Social Studio's local SQL transport, or implement a polling replacement.**
RB2B stays discontinued.

1. Inspect any existing gateway job/configuration. Administer locally on this
   Mac, without Windows SSH. Preserve local-console recovery and current DB
   connectivity. Do not change sender checkouts/processes or run migrations.
2. Locate the existing Slack signing secret, bot token, LLM key, model and
   optional model base URL. Use private mode-0600 files; ask only for missing
   variable names. Do not print secrets or paste them into chat.
3. For a fresh installation, preview/apply `outreach_gateway.prepare` with
   `--integrations slack status`, the verified cluster system ID and
   `--release <reviewed-git-commit>`. For an existing Slack installation, use
   `--extend-env-file <existing-private-env> --integrations status` and a
   NEW output path. Existing Slack/health credentials must remain unchanged.
   Inspect existing roles/files after an uncertain result before retrying.
   If Status was already installed, reuse its existing credentials; do not
   recreate its role. If the discarded Social scope was installed, follow the
   runbook's retirement steps for only that scope, retaining Slack/Status.
4. Verify all roles using `python -m outreach_gateway --env-file <new-env>
   --check`. Install or upgrade only the dedicated gateway LaunchAgent according
   to the runbook. Keep the Mac awake and its user session logged in.
5. Expose only loopback port 8788 through HTTPS. Do not expose PostgreSQL,
   SSH, Django Admin, Social Studio scheduling or directories. Run
   `scripts/probe_gateway.py --origin` with the HTTPS URL, private config,
   expected release and `--integrations slack status`. Verify cross-scope keys
   are rejected and `/v1/social/queue` returns 404. Read heartbeats if needed;
   never queue real posts or outreach as a test.
6. Create two private transfer files, each with `OUTREACH_GATEWAY_MODE=relay`
   and the verified `OUTREACH_GATEWAY_URL`, plus only these keys:
   - `gateway-openoutreach.env`: `OUTREACH_GATEWAY_SLACK_KEY` and
     `OUTREACH_GATEWAY_HEALTH_KEY`.
   - `gateway-status.env`: `OUTREACH_GATEWAY_STATUS_KEY`.
   Transfer securely to Windows LAPTOP-7HPCODSN, without DB passwords or Slack/
   model credentials. Report the URL, release, checks and transfer result only.

Leave Vercel environment updates/deployments to the Windows chat. Do not restrict
database access until every consumer, including local Social Studio, has a
verified permitted route. These instructions do not prove remote installation.
