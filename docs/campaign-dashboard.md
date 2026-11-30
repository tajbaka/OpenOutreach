# Campaign dashboard

A page that runs only on the owner's own computer. It shows, for each campaign, the LinkedIn funnel and the email funnel, including how many people hit a hard bounce. Nothing dashboard-related runs on Vercel.

## Start it

```bash
make dashboard
```

or, with every option:

```bash
.venv/bin/python -m campaign_dashboard.local --port 8787 --env-file .env --gmail-dir data/gmail
```

The defaults are port `8787`, the repository's `.env` and the repository's `data/gmail`. Then open `http://localhost:8787/dashboard`. Press Ctrl-C to stop it.

On start it prints the address, whether a Gmail key file was found for Arian's mailbox and for Eddy's mailbox, and that it is reachable only from this computer. It prints no address, token, client id or database URL.

## What it reads and writes

- The database address is `DATABASE_URL` from the environment, or else from the `.env` file. No other value is taken from that file, and nothing is added to the process environment.
- The Gmail keys are the existing sender token files on this computer, `data/gmail/arian_boundera-token.json` and `data/gmail/eddy_boundera-token.json`. It reads their client id, client secret and refresh token, opens them read-only, and never writes or refreshes them; the short-lived access token stays in memory. A missing file, or one without those three values, leaves that mailbox out and Refresh reports it as not configured. If the two files use different OAuth clients it refuses to start. Google credentials never leave this computer.
- Those token files carry the senders' wider scopes, but the dashboard only ever sends read requests to Gmail: `GET` on `gmail.googleapis.com`, plus the token `POST` to `oauth2.googleapis.com`.
- It writes only to `email_bounces_bouncenotice` and `email_bounces_bouncescan`.

## Access

The server listens on `127.0.0.1` only and answers only requests whose `Host` is `localhost:<port>` or `127.0.0.1:<port>` (anything else gets 403, which also stops other web pages reaching it through DNS rebinding). Because only this computer can reach it, there is no password: each run generates its own random password and cookie secret, never prints them, and signs every request in itself.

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

- There is no schedule. Bounces update when Refresh is pressed.
- A mailbox is refused with "running" while a scan is open and with "cooldown" for 120 seconds after a scan starts. A scan open longer than 600 seconds is closed as abandoned.
- At most 400 new messages per mailbox per scan. A scan that stops at the cap reports `capped`; press Refresh again.
- A database error rolls back the uncommitted work and still closes the scan record. One mailbox failing does not stop the other.
- Every database statement is limited to 20 seconds and waits at most 1 second for a lock; a cancelled statement answers 503.
- A token Google rejects, or a token for the wrong address, records an error for that mailbox only; the page says which mailbox needs reconnecting. Reconnecting means renewing that sender's token file with the project's existing `manage.py gmail_oauth` command; the dashboard never does it.

## What it never does

- It never sends mail, labels, archives or deletes anything in Gmail.
- It never changes outreach data. It does not stop a sequence, queue or cancel a task, or change a Lead, Deal, delivery or campaign.
- It never logs or stores a token, and logs carry counts and exception class names only. A failed request prints only its exception class name.

## Known limits

- Unbound campaigns (no immutable message version) have no per-delivery records, so they show the LinkedIn funnel and the address lookup but no email sent, bounce or reply numbers.
- A notice matched by address only (rules 3 and 4) can attribute to the wrong campaign when one address was emailed from several. Rule 4 links the person but no campaign.
- At most 400 new messages are read per mailbox per scan; large backlogs need several Refresh presses.
- A notice larger than 1 MB is parsed from its first 1 MB only.
- Notices Gmail does not label as delivery failures, or that look nothing like a delivery report, are not found.
- Replies are detected from stored messages, so a reply the sync has not stored yet is not counted.

## History

Built on 2026-11-30 as a password-protected Vercel page with an hourly scheduled scan and its own read-only OAuth client. The same day, at the owner's request, it was moved to local-only use: the Vercel functions, the schedule and the consent command were removed. The two bounce tables already exist in the shared database.
