---
name: openoutreach-calcom
description: Read or change Cal.com availability, date overrides, event-type settings and profile preferences using the API key in OpenOutreach's .env. Use for Cal.com booking-link settings; use openoutreach-calendar for direct Google Calendar meetings.
---

# Cal.com through OpenOutreach

Use Cal.com API v2 for these requests, unless the user explicitly asks for the browser. This repo folder is canonical; personal skill discovery should link here, not keep another copy.

## Connection

- The key in `.env` belongs to the single account whose ID is `CALCOM_EXPECTED_USER_ID`. Re-read live schedules and event settings for each task rather than relying on remembered IDs. Another operator's calendar needs that operator's own key. Setup details for this computer are in the local operation notes.
- Run from the OpenOutreach checkout with `.venv/bin/python` (Windows: `.venv/Scripts/python.exe`). No Django setup or daemon is needed.
- Read `CALCOM_API_KEY` and `CALCOM_EXPECTED_USER_ID` from the repo-root ignored `.env`. Never print the key, put it in a URL/command argument, or commit it. Keep `.env` private (`0600` on this Mac).
- Use HTTPS `https://api.cal.com/v2`, Bearer authentication, disabled redirects and a bounded timeout. Do not fall back to a different account or credential if access fails.
- Verify `/me` first. The key covers its owner's account and permitted resources, not automatically both Arian and Eddy. Resolve ownership before changing a team/shared event. The helper refuses PATCH if `/me.id` differs from `CALCOM_EXPECTED_USER_ID`.
- Missing, expired or revoked credentials require the user's Cal.com setup. Do not rotate/create keys or broaden access merely to resolve an API error.

## Read and resolve the target

```bash
.venv/bin/python skills/openoutreach-calcom/scripts/calcom_api.py GET /me
.venv/bin/python skills/openoutreach-calcom/scripts/calcom_api.py GET /schedules
.venv/bin/python skills/openoutreach-calcom/scripts/calcom_api.py GET /event-types
.venv/bin/python skills/openoutreach-calcom/scripts/calcom_api.py GET /schedules/SCHEDULE_ID
.venv/bin/python skills/openoutreach-calcom/scripts/calcom_api.py GET /event-types/EVENT_TYPE_ID
```

Use actual numeric IDs from those responses. Optional query parameters are repeatable `--query key=value`; inspect pagination before treating any list as complete. Check a linked event's `scheduleId` and the user's default schedule to identify the hours that govern the requested booking link. The canonical repo booking URLs live in `linkedin/calendar_links.py`; resolve them against live event slugs rather than assuming historical IDs/durations.

Interpret relative dates in the user's timezone (normally `America/Toronto`) and preserve the schedule's actual IANA timezone unless a timezone change was requested. Recurring hours, date exceptions, busy connected-calendar events and event-specific buffers/limits are different constraints. Changing one does not guarantee a bookable slot; check the slots API for a requested date when needed.

## Apply the requested change

A clear request to change specific hours or settings authorizes that scoped edit; do not ask again solely because it is a write. A setup/read request alone does not authorize changing availability, bookings, notifications, connected accounts or other settings.

1. Read the current exact resource and current official endpoint documentation. Establish the intended timezone, dates and event/schedule scope; ask only for material ambiguity.
2. Prepare a minimal JSON PATCH in an ignored `outputs/` folder. Omit unrelated fields. Treat `availability`, `overrides`, `bookingFields` and other arrays as replacements: merge the requested edits into fresh complete arrays and retain unrelated entries. Do not copy a GET response wholesale into PATCH. For all-day unavailability, verify the current override/Out of Office schema; do not invent an empty interval convention.
3. Preview with the helper, then use the same payload with `--apply` for the authorized change. Re-read/rebuild stale array payloads before applying. The helper prints the before values, sent fields and independent GET readback. It does not prove normalized or write-only fields match: inspect the readback and any dedicated settings endpoint.

```bash
.venv/bin/python skills/openoutreach-calcom/scripts/calcom_api.py PATCH /schedules/SCHEDULE_ID --body-file outputs/calcom-change.json
.venv/bin/python skills/openoutreach-calcom/scripts/calcom_api.py PATCH /schedules/SCHEDULE_ID --body-file outputs/calcom-change.json --apply
```

4. Verify the intended fields and preservation of unrelated settings, then report the schedule/event name, resulting hours/settings and timezone. If a PATCH or readback fails/times out, GET the resource before deciding whether to retry. Never blindly retry a write.

The helper supports GET/PATCH for `/me`, `/schedules` and `/event-types` (PATCH requires an individual resource). For other settings, consult the current documented endpoint and use the same repo key, ownership check, minimal changes and readback. Do not assume every UI setting or plan supports API access. Booking creation/cancellation/rescheduling and emails require the user's corresponding request.

## Verified API contracts (2026-11-17)

- [Authentication](https://cal.com/docs/api-reference/v2/introduction): `Authorization: Bearer ...`; personal keys have broad privileges. Do not use legacy v1 query-string authentication.
- [Schedules PATCH](https://cal.com/docs/api-reference/v2/schedules/update-a-schedule): version `2024-06-11`; `name`, `timeZone`, `availability`, `isDefault`, `overrides`. Weekly intervals use named days and `HH:MM` start/end; overrides use `YYYY-MM-DD` plus start/end.
- [Event types PATCH](https://cal.com/docs/api-reference/v2/event-types/update-an-event-type): version `2026-06-12`; duration, buffers, minimum booking notice, schedule assignment, booking windows/limits and other event settings. Omitted `bookingFields` remain unchanged; a provided array replaces them. Calendar-invite templates are write-only here and need their dedicated read endpoint.
- [Profile PATCH](https://cal.com/docs/api-reference/v2/me/update-my-profile): no version header required; includes name, timezone, time format, week start and default schedule. Email changes have a verification flow; do not treat submission as a verified address change.

Endpoint versions differ. The helper pins the versions above; refresh the specific contract if Cal.com rejects it or a newly requested setting is absent. User-wide booking limits require organization membership according to current docs.
