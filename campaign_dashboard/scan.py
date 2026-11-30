"""One scan per mailbox: list candidate notices, fetch new ones, parse, store, match."""

from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
import psycopg

from campaign_dashboard import config, store
from campaign_dashboard.bounce_parser import parse_bounce
from campaign_dashboard.gmail_api import GmailAuthError, GmailReadonly, bounce_query


class WrongMailbox(Exception):
    """The token belongs to an address outside the configured mailbox."""


@dataclass
class ScanResult:
    mailbox: str
    status: str
    listed: int = 0
    fetched: int = 0
    stored: int = 0
    matched: int = 0
    skipped: int = 0
    error: str = ""


def run_scan(conn, *, mailbox, trigger, gmail, now, commit, rollback) -> ScanResult:
    box = config.MAILBOXES[mailbox]
    scan_id, refused = store.begin_scan(conn, mailbox, trigger, now)
    commit()
    if scan_id is None:
        return ScanResult(mailbox, refused)
    counts = {"listed": 0, "fetched": 0, "stored": 0, "matched": 0, "skipped": 0}

    def finish(error: str) -> None:
        store.finish_scan(conn, scan_id, now=now, error=error, **counts)
        commit()

    capped = False
    try:
        if gmail.profile_email().lower() not in box.addresses:
            raise WrongMailbox()
        ids = gmail.list_message_ids(bounce_query(store.scan_window_start(conn, mailbox)))
        counts["listed"] = len(ids)
        known = store.known_message_ids(conn, mailbox, ids)
        new_ids = [i for i in ids if i not in known]
        limit = config.MAX_NEW_MESSAGES_PER_SCAN
        capped = len(new_ids) > limit
        for message_id in new_ids[:limit]:
            message = gmail.get_raw(message_id)
            counts["fetched"] += 1
            parsed = parse_bounce(message.raw)
            if parsed is None:
                counts["skipped"] += 1
                continue
            received = datetime.fromtimestamp(message.internal_ms / 1000, tz=timezone.utc)
            if store.insert_notice(conn, mailbox, message.id, message.thread_id, received, parsed):
                counts["stored"] += 1
        counts["matched"] = store.match_unmatched(conn, mailbox)
    except (GmailAuthError, WrongMailbox, httpx.HTTPError) as exc:
        finish(type(exc).__name__)
        return ScanResult(mailbox, "error", error=type(exc).__name__, **counts)
    except psycopg.Error as exc:
        # the transaction is aborted: discard it, then close the row without the lost work
        rollback()
        counts["stored"] = counts["matched"] = 0
        finish(type(exc).__name__)
        if isinstance(exc, psycopg.OperationalError):
            return ScanResult(mailbox, "error", error=type(exc).__name__, **counts)
        raise
    except Exception as exc:
        finish(type(exc).__name__)
        raise
    error = "capped" if capped else ""
    finish(error)
    return ScanResult(mailbox, "capped" if capped else "ok", error=error, **counts)


def scan_all(connect, *, trigger, env, now, http_factory=httpx.Client) -> list[ScanResult]:
    client_id = env.get("GMAIL_READONLY_CLIENT_ID", "")
    client_secret = env.get("GMAIL_READONLY_CLIENT_SECRET", "")
    results = []
    held: Exception | None = None
    for box in config.MAILBOXES.values():
        token = env.get(box.token_env, "")
        if not (client_id and client_secret and token):
            results.append(ScanResult(box.key, "not_configured"))
            continue
        http = http_factory()
        try:
            gmail = GmailReadonly(
                client_id=client_id, client_secret=client_secret, refresh_token=token, http=http
            )
            with connect() as conn:
                results.append(
                    run_scan(
                        conn,
                        mailbox=box.key,
                        trigger=trigger,
                        gmail=gmail,
                        now=now,
                        commit=conn.commit,
                        rollback=conn.rollback,
                    )
                )
        except psycopg.OperationalError as exc:
            results.append(ScanResult(box.key, "error", error=type(exc).__name__))
        except Exception as exc:
            held = held or exc
        finally:
            http.close()
    if held is not None:
        raise held
    return results
