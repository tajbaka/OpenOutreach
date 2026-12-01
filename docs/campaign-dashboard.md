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

A board in the style of a PostHog dashboard. One filter row at the top scopes every card below it:

| Filter | Values | Default |
|---|---|---|
| Date range | Last 7 days, Last 30 days, Last 90 days, This month, All time | Last 30 days |
| Sender | All, Arian, Eddy, Athena, Leili | All |
| Campaign | All campaigns, or one (the list shows name, sender and status, narrowed by the sender and status filters) | All |
| Status | All, Active, Disabled, Finished | All |
| People left to contact | Any; Some (campaigns with people never contacted yet); None (campaigns with people, all contacted) | Any |
| ICP | All, or one audience key used by the filtered campaigns (the 30 with the most people, plus the selected one) | All |

The filters live in the address bar after `#` (for example `#range=30d&sender=Arian&campaign=50`), so a reload or a bookmark keeps them and they never reach the server log. They hold only ids, keys and fixed words; an ICP value must look like an audience key (letters, digits, `.`, `_`, `:` and `-`). When a new sender or status no longer offers the selected campaign (or ICP), that filter is cleared. Days are Toronto days. The header shows when each mailbox was last refreshed and the Refresh button.

### How the date range applies

- **Funnels and rates follow a group of people (a cohort).** LinkedIn: people whose invitation was sent in the range, followed to acceptance and reply whenever those happened. Email: people who reached the email stage in the range (the earliest of their first address-lookup task and their first Gmail delivery being created; for a person with no fixed message version, also their first Gmail follow-up task), followed through lookup, sending, bounce and reply whenever those happened. An invitation sent before the range is not in the funnel even if it was accepted inside it.
- **Charts over time count events on the day they happened**: invites sent, acceptances, emails sent, hard bounces, LinkedIn replies, email replies. Up to 90 days (and This month) they are daily; All time is weekly, weeks starting on Monday.
- **Each headline number is compared with the previous period of the same length** (the same span of elapsed time just before the range starts, also across a clock change). The previous period's people are followed only until the current range starts, so both periods get the same time to accept, reply or bounce. A rate's change is in percentage points. All time has no comparison.
- The campaign table, the breakdowns and the bounce reasons follow the same cohorts as the funnels. The bounced-address list is a list to act on: people whose first bounce notice linked to a campaign arrived in the range.
- Older campaigns without a fixed message version cannot tie their email sending, bounces and replies to one campaign. Their people count in the LinkedIn numbers and in "reached the email stage / address found / not found / no answer", and are left out of every later email step. The page says how many such campaigns have people in the range whenever there are any.

The page carries a short "How these numbers work" note with the same rules.

### Cards, top to bottom

1. **Headline numbers**: Invites sent, Acceptance rate, LinkedIn reply rate, People emailed, Hard bounce rate, Email reply rate. Each tile shows the value, the people behind a rate, the change against the previous period (an arrow and a sign, green when better and red when worse; a rise in hard bounces is worse) and a small line of the matching daily events (for People emailed, people emailed for the first time that day). A "Show lines as table" switch lists every line's values.
2. **LinkedIn funnel**: Invited, Accepted, Replied, each with its count and its share of the first step, and between steps the share converted and the number who dropped off.
3. **Email funnel**: Reached email stage, Address found (inferred), Emailed, Delivered (emailed minus hard-bounced), Replied, with the same figures. Under "Address found" it says how many without an address were not found and how many have no answer yet.
4. **Outreach over time**: invites sent, acceptances and emails sent (every email, not people).
5. **Responses over time**: LinkedIn replies, email replies and hard bounces (people, on the day of their first reply or first hard bounce). It is a separate chart because its numbers are much smaller.
6. **Campaigns compared**: one row per campaign with people in the range (with the People left to contact filter set, every matching campaign, even one with nothing in the range): campaign, sender, status, created, updated, started, last send, left to contact, invited, acceptance rate, LinkedIn reply rate, emailed, hard bounce rate, email reply rate, with a small bar for each rate. Started and Last send are the Toronto days of the campaign's first and latest outreach, all time (not limited to the range): invitations, sent messages, and the daemon's connect/follow-up log, which is the only record older campaigns have of their follow-ups. A campaign has no timestamps of its own, so Created is the day its first person was added and Updated the day of the latest change to any of its people or their messages. Left to contact counts its people never contacted yet: not invited (still Qualified or Ready to Connect), not disqualified, and with no message sent or possibly sent; a failed message does not count as contact, since it may be retried. People waiting for a later follow-up are not counted. These are all time too. The "Sort by" menu offers the common orders (most recent send, the default; recently updated; newest or oldest created; newest or oldest started; most left to contact; sender; name; status; each count and rate); clicking a column header sorts by it and clicks again to reverse. Ties, such as one sender's campaigns, fall back to the most recent send, then the newest campaign. Click a campaign to filter the whole board to it.
7. **Breakdown**: pick ICP, sequence step, copy variant or sender, and a rate; the groups are ranked as bars (ties by the number of people), each labelled with the rate and the number of people behind it. Groups with fewer than 5 people behind the rate are combined into one "Other (N small groups)" row at the bottom, with its own rate from the summed counts; the table view lists every group. Steps and variants exist only for version-bound campaigns. By step and variant, the acceptance rate is for LinkedIn invites (accepted / sent), the LinkedIn reply rate is replies credited to that LinkedIn step over accepted people who got it, and the email rates are over people sent that email; a reply is credited to the last step of its channel sent before it, and a hard bounce to the email its notice is linked to.
8. **Bounce reasons**: hard-bounced people by reason (no such mailbox, blocked by the recipient's server, mail loop, mailbox full, server unreachable, other).
9. **Bounced addresses**: one row per person whose first bounce notice arrived in the range (address, name, company, bounced or delayed, reason with code, step, received, how it was matched, emails sent after the bounce, whether a later email is still queued), newest first, at most 200 with a count of the rest.

Every chart shows its values on hover or keyboard focus and has a "Show as table" switch. In the two line charts, clicking a legend entry hides or shows that line and the scale adjusts; one line always stays. An empty card says so in one line. While new data loads, the previous numbers stay on screen, dimmed; if the load fails they stay dimmed under a notice until a later load succeeds. A status line next to the filters says when the board last updated. The page follows the computer's light or dark setting.

### Measures

Every number counts people (Leads), not messages or notices; a person in two campaigns counts once in each. A percentage is blank when its denominator is zero.

- Invited: people with an invitation sent. Accepted: invited people who are connected; rate accepted / invited. Replied: accepted people with an inbound LinkedIn message after the invitation; rate replied / accepted.
- Reached the email stage: an address-lookup task or a Gmail delivery exists. Address found: an address is on the person's record (inferred). Not found: no address and at least one provider answered. No answer: no address and no provider answer yet.
- Emailed: at least one Gmail delivery sent. Hard bounced: emailed people with a permanent-failure notice linked to this campaign; rate hard bounced / emailed. Replied: emailed people with an inbound Gmail message after their first email; rate replied / emailed.

Bounce notices come from the two sender mailboxes. A notice counts in a campaign only when it is linked to one.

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
- Every database statement is limited to 20 seconds and waits at most 1 second for a lock; a cancelled statement answers 503. One board load runs a fixed seven statements, however many campaigns match.
- A token Google rejects, or a token for the wrong address, records an error for that mailbox only; the page says which mailbox needs reconnecting. Reconnecting means renewing that sender's token file with the project's existing `manage.py gmail_oauth` command; the dashboard never does it.

## What it never does

- It never sends mail, labels, archives or deletes anything in Gmail.
- It never changes outreach data. It does not stop a sequence, queue or cancel a task, or change a Lead, Deal, delivery or campaign.
- It never logs or stores a token, and logs carry counts and exception class names only. A failed request prints only its exception class name.

## Known limits

- Unbound campaigns (no immutable message version) have no per-delivery records, so they show the LinkedIn funnel and the address lookup but no email sent, bounce or reply numbers, no audience (ICP) and no steps or variants.
- A notice matched by address only (rules 3 and 4) can attribute to the wrong campaign when one address was emailed from several. Rule 4 links the person but no campaign.
- At most 400 new messages are read per mailbox per scan; large backlogs need several Refresh presses.
- The board's per-person query reads every person in the filtered campaigns, whatever the date range, but in a few set-based passes (each lookup is one grouped join: first reply, first email, first hard bounce), never one lookup per person. Its cost grows with the total size of those tables, not with the number of people times their messages. No index was added; `linkedin_task` is read in full (it has no index on its type or creation time), which is cheap at its current size.
- A notice larger than 1 MB is parsed from its first 1 MB only.
- Notices Gmail does not label as delivery failures, or that look nothing like a delivery report, are not found.
- Replies are detected from stored messages, so a reply the sync has not stored yet is not counted.

## History

Built on 2026-11-30 as a password-protected Vercel page with an hourly scheduled scan and its own read-only OAuth client. The same day, at the owner's request, it was moved to local-only use: the Vercel functions, the schedule and the consent command were removed. The two bounce tables already exist in the shared database. On 2026-12-01, again at the owner's request, the per-campaign list was replaced by the filterable board described above.
