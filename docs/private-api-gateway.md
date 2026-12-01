# Private PostgreSQL with a Vercel HTTP gateway

Status: implementation in development, not a live cutover. The dashboard stays
local. No sender changes, migrations, campaign creation or database lockdown are
part of installing this gateway.

RB2B was discontinued by the owner on 2026-11-30. This release removes its
gateway route, credential and database-role setup. The old Vercel
`/api/rb2b_webhook` returns HTTP 410 without reading credentials or writing data.
Historical records, migrations and legacy reply/accounting behavior remain.

## Connection and authorization

Vercel receives existing Slack interactions, validates the original signature
and forwards the exact body over HTTPS to the database Mac.
The Mac runs the existing handler against local PostgreSQL. Slack signatures
and timestamp checks also run on the Mac. No SQL, campaign, file or admin endpoint
is exposed. Existing sender selection, task deduplication, draft leases and Slack
UI behavior remain in their original handlers.

The gateway has only two exact routes, each with a different random credential:

| Route | Method | Credential | Work |
| --- | --- | --- | --- |
| `/v1/slack/interactions` | POST | `OUTREACH_GATEWAY_SLACK_KEY` | Existing signed Slack interactions |
| `/v1/health` | GET | `OUTREACH_GATEWAY_HEALTH_KEY` | Read-only database/grant readiness |

Credentials are bearer headers, at least 32 characters, independently generated.
The health credential cannot authorize Slack interactions. A stolen integration
credential is still sensitive; keep the original provider checks and protect the
host. Network isolation does not replace application authorization.

The API listens only on `127.0.0.1:8788` using Waitress. Put an HTTPS reverse proxy
in front of it. On this Mac, Tailscale Funnel can publish **this HTTP port only**:
`tailscale funnel --bg 8788`. Inspect any existing Serve/Funnel configuration first
and scope Funnel permission to the database Mac. This is a public authenticated
API, not private Tailscale access for Vercel. Never Funnel PostgreSQL, SSH, Django
Admin, a directory or the dashboard. A named Cloudflare Tunnel is another option;
a temporary quick-tunnel hostname is not a production configuration.

## Installation on the database Mac

1. Install and administer locally on the database Mac. Windows SSH is not needed
   or authorized (owner decision, 2026-11-30). Verify local-console recovery and
   inspect existing host networking. Keep the current database routes open.
2. Install into a separate release directory and virtual environment, not the
   workers' checkout or interpreter. `scripts/build_gateway_bundle.py <new-dir>`
   copies only the required source files and a SHA-256 manifest. Then install
   `python -m pip install -r requirements/gateway.txt` in that environment.
3. Locate the existing Slack signing secret, bot token and model key/base/model
   on the host or their original provider configuration. Never
   print them or paste them in chat. Vercel Secret values cannot be read back in
   its settings, and a blank CLI pull is not evidence that they are unset.
4. Preview `python -m outreach_gateway.prepare --admin-env-file <existing-env>
   --provider-env-file <private-provider-env> --output <private-gateway-env>`.
   Apply additionally requires `--apply --expected-system-id <verified-cluster>`.
   It connects on loopback, creates one new non-superuser Slack role with only the
   listed grants and writes a new mode-0600 environment file. It refuses existing
   roles/files instead of rotating credentials. An uncertain failure requires
   inspection of the existing file/roles before retrying. No row data changes.
5. Run `python -m outreach_gateway --env-file <private-gateway-env> --check`, then
   run without `--check`. Configuration and permissions must pass before serving.
   Preview `python -m outreach_gateway.install_macos --env-file <private-gateway-env>`
   and add `--apply` to install a dedicated user launchd job. It refuses to replace
   an existing job. Retain its exact release path for rollback. This user agent
   starts at login; the host user session must remain logged in, and the Mac must
   remain awake and available. It does not alter the database host's own startup.
6. Publish the API's loopback port through the chosen HTTPS proxy. Verify the
   certificate and public reachability independently of Tailscale client routing.
   Confirm unauthenticated requests and cross-route credentials fail.

The API owns a bounded background executor so Slack can acknowledge immediately
while draft/context jobs continue. Capacity is reserved before acknowledging;
full capacity returns an error instead of accepting and dropping work. Shutdown
waits for accepted jobs. Provider-specific recovery still governs interrupted
jobs; no automatic send retry is added. A host crash can still interrupt work,
as with the previous serverless runtime.

## Vercel rollout and rollback

The existing production deployment and environment remain the rollback until the
new path is verified. Deploy this source independently of `main` so automatic
worker updaters cannot create an unrelated rollout.

Set these variables for the reviewed deployment environment:

```
OUTREACH_GATEWAY_MODE=relay
OUTREACH_GATEWAY_URL=https://<verified-public-api-host>
OUTREACH_GATEWAY_SLACK_KEY=<new secret>
OUTREACH_GATEWAY_HEALTH_KEY=<different new secret>
```

Keep `SLACK_SIGNING_SECRET` in Vercel for ingress checks.
The host retains its restricted `DATABASE_URL`, Slack bot and model credentials.
After verification, remove database credentials
from the new Vercel deployment, and remove unnecessary bot/model credentials from
its environment. Old deployments may retain their original environment: removal
from project settings is not credential revocation. Review any other consumers
before rotating the old shared superuser password.

Remove retired `RB2B_DATABASE_URL`, `RB2B_WEBHOOK_TOKEN`, `RB2B_SLACK_CHANNEL_ID`
and `OUTREACH_GATEWAY_RB2B_KEY` from the new deployment's environment. Verify
HTTP 410 on its old webhook even with the former token. A rollback must retain
the retirement; an older deployment can still contain the active receiver and
its secrets. Check old deployment URLs and disable old provider delivery before
declaring the live receiver retired. Do not revoke a shared database role just
because RB2B used it. No RB2B role has been installed by this Windows work; if
someone installed an earlier gateway candidate on the Mac, inspect and retire
only its dedicated RB2B login locally after confirming its ownership.

Explicit relay mode never falls back to direct PostgreSQL. Invalid configuration,
bad TLS, redirects or an unavailable gateway fail closed. POSTs are never retried
by the relay: a timeout after forwarding can have an unknown committed outcome.
Preserve the existing handler/provider deduplication and never manufacture a new
outbound action to test recovery.

Before promotion, call `/api/gateway_health` on the Vercel deployment with its
health bearer credential. This traverses Vercel, public HTTPS, the Mac process
and the restricted local Slack database login; it performs only read-only checks.
Test missing credentials, wrong-scope credentials, invalid Slack signatures,
the absent RB2B origin route, the HTTP 410 retired webhook, unknown paths and
provider-body preservation. Exercise
actual successful writes only against disposable PostgreSQL with synthetic data;
do not queue real outreach as a deployment test. If the new route fails, roll
back the Vercel deployment while the old database route is still available.

`scripts/probe_gateway.py --base-url <https-origin> --env-file <private-env>
--expected-release <release> --origin` performs the read-only origin checks.
Run again with the Vercel deployment URL and without `--origin` for the public
Vercel path. The helper never queues an action or prints a credential.

The 2026-11-30 source audit found two more consumers to account for before
lockdown: Social Studio reads/writes the two personal-post/repost queue tables,
and Status Checker's optional collector reads email-only daemon heartbeats.
Neither has a gateway route in this release. Status Checker's own monitoring
database is separate on Neon. Demo Studio has no direct shared SQL connection.
Verify Status Checker's live configuration and cover these consumers before the
separate Tailscale/firewall lockdown. Keep local Mac console recovery throughout.

## Local tests

Run without application credentials or the main test suite's database fixtures:

```
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHON_DOTENV_DISABLED=1 python -m pytest \
  -c tests/gateway/pytest.ini --confcutdir=tests/gateway tests/gateway -q
```

The tests invoke both sides of the HTTP boundary and the existing dispatch code
with blocked database/provider calls. They do not claim live Vercel or Mac
verification. Existing Slack regressions and disposable-PostgreSQL permission/
write tests are also required before production promotion.
