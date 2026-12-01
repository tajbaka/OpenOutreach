# Mac handoff: all three gateway consumers

Use the latest reviewed commit on `codex/private-api-gateway` in a separate
release directory. Read `docs/private-api-gateway.md`. This supersedes the
earlier Slack-only handoff pinned to a52381b. RB2B stays discontinued.

1. Inspect any existing gateway job/configuration. Administer locally on this
   Mac, without Windows SSH. Preserve local-console recovery and current DB
   connectivity. Do not change sender checkouts/processes or run migrations.
2. Locate the existing Slack signing secret, bot token, LLM key, model and
   optional model base URL. Use private mode-0600 files; ask only for missing
   variable names. Do not print secrets or paste them into chat.
3. For a fresh installation, preview/apply `outreach_gateway.prepare` with
   `--integrations slack social status`, the verified cluster system ID and
   `--release <reviewed-git-commit>`. For an existing Slack installation, use
   `--extend-env-file <existing-private-env> --integrations social status` and a
   NEW output path. Existing Slack/health credentials must remain unchanged.
   Inspect existing roles/files after an uncertain result before retrying.
4. Verify all roles using `python -m outreach_gateway --env-file <new-env>
   --check`. Install or upgrade only the dedicated gateway LaunchAgent according
   to the runbook. Keep the Mac awake and its user session logged in.
5. Expose only loopback port 8788 through HTTPS. Do not expose PostgreSQL,
   SSH, Django Admin or directories. Run `scripts/probe_gateway.py --origin`
   with the HTTPS URL, private config, expected release and
   `--integrations slack social status`. Verify each scope rejects other keys.
   Read heartbeats/known queue statuses if needed; never queue real posts or
   outreach as a test.
6. Create three private transfer files, each with `OUTREACH_GATEWAY_MODE=relay`
   and the verified `OUTREACH_GATEWAY_URL`, plus only these keys:
   - `gateway-openoutreach.env`: `OUTREACH_GATEWAY_SLACK_KEY` and
     `OUTREACH_GATEWAY_HEALTH_KEY`.
   - `gateway-social.env`: `OUTREACH_GATEWAY_SOCIAL_KEY`.
   - `gateway-status.env`: `OUTREACH_GATEWAY_STATUS_KEY`.
   Transfer securely to Windows LAPTOP-7HPCODSN, without DB passwords or Slack/
   model credentials. Report the URL, release, checks and transfer result only.

Leave Vercel environment updates/deployments to the Windows chat. Do not restrict
database access until all enabled consumers have been verified on the new path.
