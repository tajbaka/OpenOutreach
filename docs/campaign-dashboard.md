# Campaign dashboard

A password-protected page at `/dashboard` on the existing Vercel project. It shows, for each campaign, the LinkedIn funnel and the email funnel, including how many people hit a hard bounce.

**Status: not live.** The code is written and tested, but nothing works until the rollout steps below are done. Each step needs the owner's go-ahead. Until the variables are set the page answers "The dashboard is not configured yet.", and until the migration reaches the database the data views answer `{"setup": false}`.

## What the page shows

One row per campaign, with filters for sender (all, Arian, Eddy, Athena, Leili), status (all, active, disabled, finished) and period (30 days, 90 days, 1 year, all). A campaign is in the period if an invitation or a delivery was sent in it. Click a row for the detail view: by audience, by step, by variant, and the list of bounced people.

Every number counts people (Leads), not messages or notices. A percentage is blank when its denominator is zero.

LinkedIn funnel:

- Invited: people with an invitation sent.
- Accepted: invited people who are connected. Rate is accepted / invited.
- Replied: accepted people with an inbound LinkedIn message after the invitation. Rate is replied / accepted.
- Follow-ups: per step, deliveries sent, failed and unclear.

Email funnel (only for version-bound campaigns; an unbound campaign shows its address lookup only):

- Reached lookup: people whose email step started (an address-lookup task or a Gmail delivery exists).
- Address found: reached people with an address. Not found: no address and at least one provider answered. No answer: no address and no provider answer yet. Each is a share of reached.
- Held: people whose next email waits on an attachment hold.
- Emailed: people with at least one Gmail delivery sent.
- Hard bounced: emailed-campaign people with a permanent-failure notice linked to this campaign. Rate is hard bounced / emailed.
- Delayed: people with only temporary-failure notices (no hard notice).
- Replied: emailed people with an inbound Gmail message after their first email. Rate is replied / emailed.

Bounce notices come from the two sender mailboxes. A notice counts in a campaign only when it is linked to one. The detail view shows, for each bounced person, the reason, the step, how the notice was matched, the number of emails sent after the bounce and whether a later email is still queued.

## How bounces are found and matched

A scan lists mailbox messages from mail-delivery senders or with failure subjects since the last good scan (minus two days; the first scan starts 2026-09-01), fetches the ones not stored yet, and parses each. A message that is not a delivery report is skipped. A notice larger than 1 MB (1,048,576 bytes) is parsed from its first 1 MB: the delivery status and the original's headers come before any returned attachment. A report with several failed recipients stores the first. Values are cut to their column widths and stripped of control characters, and each stored notice is committed on its own: a notice the table still refuses is counted as skipped and never stops the scan. Stored rows go to `email_bounces_bouncenotice`; each scan leaves a row in `email_bounces_bouncescan`.

The four links on a notice (Lead, delivery, message, campaign) are plain id columns without database foreign keys, so the dashboard never locks outreach rows. The metrics join each id to the real row; an id whose row is gone is simply not counted.

Matching, in order. Rules 2 and 3 accept a delivery sent up to 5 minutes after the notice (clock tolerance); rules 1 and 4 use no time window.

1. Message ID: the bounced email's Message-ID equals a stored outbound Gmail message. The bounce is tied to a delivery and campaign only when that message proves it (Gmail channel, same enrollment, same Lead). Otherwise it links the person and message with no campaign.
2. Thread: same Gmail thread, and a Lead with the bounced address. Links to that Lead's latest sent Gmail delivery before the notice.
3. Recipient: a Lead with the bounced address and a sent delivery from the mailbox's senders before the notice. If several Leads share the address, the one with the latest email before the notice wins.
4. Lead only: exactly one Lead has the address but no delivery matches. The person is linked with no campaign and is not counted in any campaign.

A notice that matches nobody stays stored with no links.

## Scans

- Hourly, from the Vercel schedule `bounce-scan` (`7 * * * *`) calling `/api/dashboard_cron` with the bearer secret `CRON_SECRET`.
- On demand, from the Refresh button. A mailbox is refused with "running" while a scan is open and with "cooldown" for 120 seconds after a scan starts. A scan open longer than 600 seconds is closed as abandoned.
- At most 400 new messages per mailbox per scan. A scan that stops at the cap reports `capped`; press Refresh again.
- A database error rolls back the uncommitted work and still closes the scan record. One mailbox failing does not stop the other.
- Every database statement from the two functions is limited to 20 seconds and waits at most 1 second for a lock; a cancelled statement answers 503.
- A token Google rejects, or a token for the wrong address, records an error for that mailbox only; the page says which mailbox needs reconnecting.

## Vercel variables

Seven are new; `DATABASE_URL` already exists. Add the new ones for Production as sensitive values. They are Vercel-only and are not in `linkedin/env_spec.py` or `.env.example`.

| Variable | Notes |
|---|---|
| `DATABASE_URL` | Existing. |
| `DASHBOARD_PASSWORD` | At least 16 characters. |
| `DASHBOARD_COOKIE_SECRET` | At least 32 characters. The sign-in cookie it signs lasts seven days. |
| `CRON_SECRET` | At least 16 characters. Vercel sends it as the bearer token on scheduled calls. |
| `GMAIL_READONLY_CLIENT_ID` | From the read-only OAuth client. |
| `GMAIL_READONLY_CLIENT_SECRET` | From the same client. |
| `GMAIL_READONLY_REFRESH_TOKEN_ARIAN_BOUNDERA` | Printed name from the consent command. |
| `GMAIL_READONLY_REFRESH_TOKEN_EDDY_BOUNDERA` | Same, for Eddy's mailbox. |

Generate the password, cookie secret and schedule secret locally and never paste them into chat or a tracked file:

```bash
.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Rollout (every step needs the owner's go-ahead)

Do not do any of these without being told to at that step.

1. Check before the first push. Run these on the branch head: the `dashboard` suite is registered by a later commit and does not exist on the first commit.

   ```bash
   .venv/bin/python -m pytest tests/email_bounces -q -p no:cacheprovider
   LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8 .venv/bin/python scripts/qa_campaigns.py --suite dashboard
   ```

2. First push: the schema only. Merge the migration commits alone to `main` and push. Any push to `main` also triggers a Vercel deploy, and the sender machines pull, migrate and reload their child processes on their own. Do not run `migrate` from another machine unasked.
3. Confirm the tables exist (read-only):

   ```bash
   .venv/bin/python manage.py shell -c "from django.db import connection as c; cur=c.cursor(); cur.execute(\"SELECT to_regclass('email_bounces_bouncenotice'), to_regclass('email_bounces_bouncescan')\"); print(cur.fetchone())"
   ```

   Both names must print, not `None`.

   Then, before the second push, time the campaign list query against the shared database, read-only: run `EXPLAIN (ANALYZE, BUFFERS)` on the queries of `campaign_dashboard.metrics.list_campaigns` (status `all`, 90 days) inside a transaction that is rolled back. Stop and report if any takes more than a few seconds.
4. Read-only OAuth client (owner, in the existing Google Cloud project): create an OAuth client of type "Desktop app" named `OpenOutreach dashboard (read-only)` and save its JSON as `data/gmail/dashboard-oauth-client.json`. Record here whether the consent screen is in testing mode: in testing mode Google expires refresh tokens after seven days.
5. Consent, once per mailbox, each owner signing in as that mailbox:

   ```bash
   .venv/bin/python manage.py dashboard_gmail_consent --account arian_boundera
   .venv/bin/python manage.py dashboard_gmail_consent --account eddy_boundera
   ```

   Each run writes `data/gmail/dashboard-readonly-<account>.token` (mode 0600) and prints the variable name and the `vercel env add` line. It refuses the senders' OAuth client (by path or by the same client id in a copy), any scope other than read-only, a missing refresh token, and a Google account outside the chosen mailbox. Signing in with the wrong Google account saves nothing but leaves an unused read-only grant on that account; remove it in Google Account → Security → third-party access (the `OpenOutreach dashboard (read-only)` app).
6. Set the seven Vercel variables (the printed command for each token, `vercel env add <NAME> production --sensitive` for the rest), then delete the two `.token` files.
7. Second push: run the full checks on the whole branch, then merge and push.

   ```bash
   .venv/bin/python -m pytest tests/email_bounces tests/campaign_dashboard tests/test_startup_checks.py -q -p no:cacheprovider
   LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8 .venv/bin/python scripts/qa_campaigns.py --suite dashboard
   ```

   Confirm the Vercel deployment is Ready and the schedule `bounce-scan` is listed. An hourly schedule is within the free plan's limit. Only if the deployment rejects `schedules`, use `"crons": [{"path": "/api/dashboard_cron", "schedule": "0 12 * * *"}]` in `vercel.json` instead and change `SCHEDULE_LABEL` in `campaign_dashboard/page.py` to "Refreshes once a day".
8. First Refresh: open `/dashboard`, sign in and press Refresh. Repeat while a mailbox reports `capped`. Press Refresh again after two minutes: no new rows should appear.
9. Safety checks: signed out, `/dashboard?view=data` returns 401; `/api/dashboard_cron` without the secret returns 401; a Refresh leaves the counts of `linkedin_outbounddelivery` rows by status and `linkedin_task` rows by status unchanged.
10. Record the consent date here. Eight days later confirm "Last refreshed" is current for both mailboxes. If Google expired the tokens, the consent screen is in testing mode: publish it, then repeat steps 5 and 6.

Consent date: not yet done. Consent screen status: not yet recorded.

## Reconnect a mailbox

When the page says a mailbox needs reconnecting (Google rejected its token, or the token belongs to another address), repeat steps 5 and 6 for that mailbox with `vercel env rm <NAME> production` first, then redeploy so the function sees the new value.

## Turn it off

Delete `DASHBOARD_PASSWORD` in Vercel: the page then answers "not configured" and serves no data. This does not stop the hourly Gmail scan; to stop it, also remove the `bounce-scan` schedule from `vercel.json` or delete `CRON_SECRET` (without it every scheduled call is refused). To remove it fully, delete the `/dashboard` rewrite and the `bounce-scan` schedule from `vercel.json` and remove `api/dashboard.py` and `api/dashboard_cron.py`. The two tables are harmless and can stay.

## What it never does

- It never sends mail, labels, archives or deletes anything in Gmail. The only Gmail request is `GET` on `gmail.googleapis.com` with the single scope `https://www.googleapis.com/auth/gmail.readonly`; the only other call is the token `POST` to `oauth2.googleapis.com`.
- It never changes outreach data. Its functions write only to `email_bounces_bouncenotice` and `email_bounces_bouncescan`. It does not stop a sequence, queue or cancel a task, or change a Lead, Deal, delivery or campaign.
- It never logs or stores a token, and logs carry counts and exception class names only.

The read-only Gmail token is separate from the senders' tokens (`data/gmail/*-token.json`) and lives only in Vercel.

## Known limits

- Unbound campaigns (no immutable message version) have no per-delivery records, so they show the LinkedIn funnel and the address lookup but no email sent, bounce or reply numbers.
- A notice matched by address only (rules 3 and 4) can attribute to the wrong campaign when one address was emailed from several. Rule 4 links the person but no campaign.
- At most 400 new messages are read per mailbox per scan; large backlogs need several Refresh presses.
- Notices Gmail does not label as delivery failures, or that look nothing like a delivery report, are not found.
- Replies are detected from stored messages, so a reply the sync has not stored yet is not counted.
