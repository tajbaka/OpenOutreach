---
name: boundera-demo-research
description: Trace an inbound Boundera demo request or booking through Calendar, Gmail and PostHog, then research the company, attendee roles and current FedRAMP Marketplace status. Use for new-demo research, booking-source questions and prospect briefs before an inbound call. Research only; does not send messages, update CRM or schedule monitoring.
---

# Boundera Demo Research

Produce a sourced brief answering: who booked, how the booking happened, what
the company sells, what the attendee does, and where the relevant offering
stands on the FedRAMP Marketplace. Run the full workflow for an inbound-demo
research request; respect a narrower request for attribution or company research.

## Scope and local tools

This is an on-demand, read-only investigation. A research request authorizes the
necessary scoped reads without another permission question. Return the brief in
chat. It does not authorize emails or drafts, Calendar/Cal.com changes, CRM or
Sheet updates, campaign enrollment, analytics changes, or recurring monitoring.
Route any separately requested action through its corresponding skill.

The canonical source lives in OpenOutreach's `skills/boundera-demo-research/`;
the personal skill may be a symlink. On this Mac, run commands from
the OpenOutreach checkout root with `.venv/bin/python`. All paths
below are relative to that **repository root**, not the personal skills folder.
On another machine, resolve the actual checkout and its configured credentials;
the Mac's credential availability does not establish access elsewhere.

Read the applicable existing instructions before accessing each source:

| Source | Instructions |
| --- | --- |
| Meeting identity, guests and scheduled time | `skills/openoutreach-calendar/SKILL.md` |
| Booking confirmation, demo email and relevant prior conversation | `skills/gmail-oauth/SKILL.md` and `skills/gmail-read/SKILL.md` |
| Website journey and attribution | `skills/posthog-analytics/SKILL.md` |
| Additional Cal.com booking details, if needed | `skills/openoutreach-calcom/SKILL.md`; verify `/me`, then use documented booking GETs |

Use the existing repo APIs and authentication; honor an explicitly requested
browser workflow. Never substitute the PostHog write key for a failed read key.
Keep secrets, raw event properties and unrelated personal data out of output.
If one source is unavailable, identify the precise gap and continue the useful
independent research. Missing access is not a negative finding.

## Resolve the incoming demo

Accept a name, email, company, meeting date, booking link/UID, or the current
conversation's identified prospect. Reuse verified identity from the chat,
while refreshing facts that can change. Interpret dates in the user's timezone
(normally `America/Toronto`). Do not ask for an email or company that the booking
already supplies.

- Search the specified Calendar window by name/email. For a request such as
  "research my latest demo," start with recent booking confirmations and the
  next seven days of Calendar events, expanding only when needed. Use the
  established owner: Arian's "my calendar/email" means Arian; Eddy/Chuka use
  their mapped account. Ask only when multiple plausible bookings remain.
- Capture the confirmed attendee email/domain, company identity, meeting title,
  scheduled start/end, organizer, guests and booking UID. Separate the time a
  booking was created from the future meeting time. Check cancellation or
  reschedule context before calling a booking current.
- Search the correct mailbox narrowly for the exact attendee and confirmation.
  Read matching messages, not just snippets. A Cal.com confirmation's
  `/booking/<UID>` link can connect the invite to analytics even when PostHog
  has no identified person profile.
- Include substantive prior replies or stated needs if present. An automated
  demo follow-up is evidence of that email, not proof of a reply, an email-link
  click, budget or a qualified opportunity. An email-only request is a lead,
  not a booked meeting.

## Trace the website source

Verify the configured PostHog project through the read API. Follow
`skills/posthog-analytics/SKILL.md` for credentials, bounded HogQL SELECTs,
timeouts and safe property selection.

1. Start around the **booking-created timestamp** from its confirmation or
   provider record. Query `demo_booked`, `demo_requested` and
   `lead_form_submitted` for `properties.event_id = 'cal-<UID>'`. Adapt to the
   live event schema rather than assuming all three events always fire.
2. An exact booking-ID match establishes the link to that booking. Follow its
   `distinct_id` and `$session_id` to reconstruct the journey. Multiple event
   names sharing a booking ID count as one booking. An anonymous visitor can
   still be linked this way; geography or timing alone cannot identify them.
3. Read the landing URL, entry referrer, recorded campaign tags/click IDs,
   relevant page views and CTA, email submission, and accepted booking event.
   Useful fields include `source_path`, `source_location`, `cta_label`,
   `surface`, `contact_method`, `flow`, `lead_event_id`, `booking_status` and
   `$session_id`. Select fields explicitly; never dump complete properties.
   Strip sensitive URL parameters before quoting URLs.
4. Distinguish a dedicated `/request-demo` page, a homepage/pricing CTA opening
   a modal, and an external Cal.com tab. A matching `demo_booking_popup` event
   supports an embedded booking. A follow-up email sent shortly beforehand
   does not establish that its link caused the booking.
5. If the exact booking event is missing, check legacy events and any recorded
   lead/submission ID that can be joined through an existing authorized
   read-only record. A nearby anonymous submission remains a candidate until
   an identity bridge is found. External booking, opt-out and missing tracking
   can leave gaps; absence of an event does not disprove a website origin.
6. Separate **observed session source** from **original discovery**. Google
   referral without ad tags is consistent with organic search; it does not
   prove the person never saw an ad. Direct/untagged traffic is unresolved.
   Never invent a search term or infer a paid campaign from `fbclid` alone.
   Trace earlier sessions for the same verified visitor only when useful,
   with a stated lookback and limits. Do not equate other devices or coworkers.

If paid campaign detail is relevant and supported by recorded IDs, use the
available Boundera Meta ads skill/connector and verify the ad account. If the
user asks whether outbound caused the visit, check exact positive send/message
records; campaign membership, a research CSV, or an email-domain match is not
proof of contact. Do not launch collectors, enrichment, workers or publishers
to perform research.

## Research the company and people

Browse current public sources. Resolve the company using the booking's email
domain and official website before relying on similar company or person names.
Prefer company product pages, leadership pages, trust centers, official
announcements and government records.

- Explain the product in plain language, named offerings, customers and use
  cases. Include scale, founding date, funding or government traction only when
  verified and useful; label company-reported metrics as such.
- Find the attendee's current published title and professional remit. Match
  the employer as well as the name. Prefer a current company bio or the
  person's profile; use dated announcements when these are unavailable.
  A search-indexed excerpt can support a provisional finding, but disclose
  that limitation if the underlying page cannot be checked. Do not invent
  profile URLs, tenure, decision authority or reporting lines.
- Keep a job description's responsibilities separate from verified facts
  about the individual. It can show that the role includes FedRAMP readiness;
  it does not prove a funded project, target date or the person's actual scope.
- Research other invited guests when their verified role helps understand
  the call. Do not identify a guest solely from an email username.
- Summarize public trust-center claims accurately. An audit report listed
  behind an access gate is not a report you inspected. Do not request access
  or submit a security-review form as part of this workflow.

## Establish current FedRAMP placement

For software vendors/CSPs, check the live official
[FedRAMP Marketplace](https://www.fedramp.gov/marketplace/products/) by both
provider and product names, including supported aliases. For an assessor or
advisor, use the relevant Marketplace directory and describe that relationship
instead of forcing it into a CSP certification stage.

- For each relevant exact match, record the offering name, package ID, phase,
  status, certification type, path, class, certified-since date and agency
  authorization count **when shown**, plus its product URL and check date.
  Multiple offerings can have different statuses; preserve those distinctions.
- Use the current official labels. Preserve distinctions between Legacy Ready,
  Initial Implementation, In Process, Certified, remediation and CAP notices.
  An unknown/blank field is not zero, and current status does not prove a
  future Rev5-to-20x transition or which offering is in scope for this call.
- If web extraction only returns a JavaScript loading shell, it is not an
  empty catalog. Inspect the public catalog data/embedded records, or use the
  browser search. OpenOutreach also documents the official FedRAMP data feed
  in `docs/codex-fedramp-marketplace-listener.md`. That legacy feed can lag the
  live catalog: check its update metadata, schema and coverage against the
  current Marketplace. Prefer the live catalog when they differ; a successful
  HTTP response does not establish freshness. Never use absence in an older
  or smaller feed alone to establish a current no-match finding. Fetch public
  data directly, not the database-writing collector/listener commands. Do not
  evaluate scraped JavaScript as code.
- Before reporting no match, actually search the current catalog for the
  resolved provider and its known product names. Report **"No public listing
  found under these names as of [date]"** and keep the certification status
  unknown. Search-engine silence or a failed catalog fetch is insufficient.
- Government contracts, VA use, HIPAA, SOC 2, a FedRAMP-certified underlying
  cloud, and job postings about readiness do not establish that this offering
  has a FedRAMP certification. Keep them as separate evidence.

## Deliver the brief

Lead with the useful answer, then cover these areas concisely:

- **Booking/source:** prospect, company, meeting time; confirmed or unresolved
  website origin; a short journey in local time and the evidence linking it.
- **Company:** plain-language business, relevant products and customers.
- **People:** exact published roles, relevance to the call, identity/source gaps.
- **Marketplace:** exact offering status or scoped no-match finding; check date
  and direct official source. Use a small table if several offerings matter.
- **Interpretation:** a short, explicitly labeled Boundera-fit hypothesis and
  the main unknowns, grounded in the findings rather than a qualification score.

Link sources next to the claims they support. Add the PostHog replay link when
the session/recording is verified, and a mailbox-aware thread or Calendar link
when useful. Distinguish confirmed facts, inference and unavailable evidence.
Keep detailed IDs and query mechanics out of the brief unless needed to explain
confidence. Do not save prospect information into this reusable skill.

For a requested discovery-question plan or Sales Motion tab, continue with
`skills/boundera-sales-motion/SKILL.md` and its required references, using these
findings as context. This research workflow alone does not create a tracker.
