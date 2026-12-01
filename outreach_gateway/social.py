"""Fixed Social Studio queue operations; no worker, campaign or arbitrary SQL API."""
from datetime import datetime, timezone
import re

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

TABLES = {"repost": "linkedin_linkedinrepost", "post": "linkedin_linkedinpost"}
POST_FIELDS = ("operator", "commentary", "media_kind", "media_url", "media_sha256",
               "media_bytes", "media_name", "document_title")
REPOST_FIELDS = ("operator", "post_url", "commentary")
STATES = {"queued", "running", "sent", "failed", "uncertain", "skipped"}
MAX_REFS = 500


class InvalidRequest(ValueError):
    pass


class PayloadConflict(ValueError):
    pass


def text(value, maximum, *, empty=False):
    if not isinstance(value, str) or len(value) > maximum or "\x00" in value or (not empty and not value.strip()):
        raise InvalidRequest("invalid_text")
    return value  # Never trim or rewrite approved copy.


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(text(value, 64).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise InvalidRequest("timezone_required") from None


def validate(data):
    if (not isinstance(data, dict) or not isinstance(data.get("kind"), str)
            or not isinstance(data.get("operation"), str) or data["kind"] not in TABLES
            or data["operation"] not in {"put", "cancel", "status"}):
        raise InvalidRequest("invalid_operation")
    kind, operation = data["kind"], data["operation"]
    allowed = {"kind", "operation", "externalRefs" if operation == "status" else "externalRef"}
    if operation == "put":
        allowed |= {"operator", "commentary", "scheduledFor"}
        allowed |= {"postUrl"} if kind == "repost" else {"mediaKind", "mediaUrl", "mediaSha256", "mediaBytes", "mediaName", "documentTitle"}
    if set(data) - allowed:
        raise InvalidRequest("unknown_fields")
    if operation == "status":
        refs = data.get("externalRefs")
        if not isinstance(refs, list) or len(refs) > MAX_REFS:
            raise InvalidRequest("invalid_references")
        return kind, operation, {"refs": list(dict.fromkeys(text(ref, 100) for ref in refs))}
    values = {"external_ref": text(data.get("externalRef"), 100)}
    if operation == "cancel":
        return kind, operation, values
    if not isinstance(data.get("operator"), str) or data["operator"] not in {"Arian", "Chuka"}:
        raise InvalidRequest("invalid_operator")
    values.update(operator=data["operator"], commentary=text(data.get("commentary"), 3000, empty=True),
                  scheduled_for=timestamp(data.get("scheduledFor")))
    if kind == "repost":
        post_url = text(data.get("postUrl"), 200)
        if not re.fullmatch(r"https://www\.linkedin\.com/feed/update/urn:li:(?:activity|ugcPost|share):\d+/?", post_url):
            raise InvalidRequest("invalid_post_url")
        values["post_url"] = post_url
    else:
        values.update(media_kind=data.get("mediaKind", ""), media_url=text(data.get("mediaUrl", ""), 500, empty=True),
                      media_sha256=text(data.get("mediaSha256", ""), 64, empty=True), media_bytes=data.get("mediaBytes"),
                      media_name=text(data.get("mediaName", ""), 200, empty=True),
                      document_title=text(data.get("documentTitle", ""), 200, empty=True))
        if not isinstance(values["media_kind"], str) or values["media_kind"] not in {"", "image", "document"}:
            raise InvalidRequest("invalid_media_kind")
        if not values["media_kind"]:
            if not values["commentary"].strip() or any(values[f] for f in ("media_url", "media_sha256", "media_name", "document_title")) or values["media_bytes"] is not None:
                raise InvalidRequest("invalid_text_post")
        else:
            if not re.fullmatch(r"https://cdn\.sanity\.io/files/9z0vtvpx/production/[0-9a-f]{40}\.[a-zA-Z0-9]+", values["media_url"]):
                raise InvalidRequest("invalid_media_url")
            if not re.fullmatch(r"[0-9a-f]{64}", values["media_sha256"]):
                raise InvalidRequest("invalid_media_hash")
            if type(values["media_bytes"]) is not int or not 0 < values["media_bytes"] <= 100 * 1024 * 1024:
                raise InvalidRequest("invalid_media_size")
            if not values["media_name"].strip() or any(c in values["media_name"] for c in ("/", "\\", "\r", "\n")):
                raise InvalidRequest("invalid_media_name")
            if values["media_kind"] == "document" and not values["document_title"].strip():
                raise InvalidRequest("missing_document_title")
    return kind, operation, values


def iso(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if value else None


def execute(conn, kind, operation, values):
    table = sql.Identifier(TABLES[kind])
    if operation == "status":
        extra = sql.SQL(", char_length(commentary) AS commentary_length") if kind == "repost" else sql.SQL("")
        rows = conn.execute(sql.SQL("SELECT external_ref,status,result_url,error_type,started_at,completed_at{} FROM {} WHERE external_ref=ANY(%s)").format(extra, table), (values["refs"],)).fetchall()
        result = []
        for row in rows:
            item = {"externalRef": row["external_ref"], "status": row["status"], "resultUrl": row["result_url"] or None,
                    "errorType": row["error_type"] or None, "startedAt": iso(row["started_at"]), "completedAt": iso(row["completed_at"])}
            if kind == "repost":
                item["commentaryLength"] = row["commentary_length"]
            result.append(item)
        return {"results": result}
    if operation == "cancel":
        row = conn.execute(sql.SQL("UPDATE {} SET status='skipped',completed_at=now(),updated_at=now() WHERE external_ref=%s AND status='queued' RETURNING status").format(table), (values["external_ref"],)).fetchone()
        if row is None:
            row = conn.execute(sql.SQL("SELECT status FROM {} WHERE external_ref=%s").format(table), (values["external_ref"],)).fetchone()
        return {"status": row["status"] if row else None}
    fields = REPOST_FIELDS if kind == "repost" else POST_FIELDS
    columns = ("external_ref", *fields, "scheduled_for")
    names = sql.SQL(",").join(map(sql.Identifier, columns))
    placeholders = sql.SQL(",").join(sql.Placeholder() for _ in columns)
    same = sql.SQL(" AND ").join(sql.SQL("{}.{} IS NOT DISTINCT FROM EXCLUDED.{}").format(table, sql.Identifier(f), sql.Identifier(f)) for f in fields)
    statement = sql.SQL("INSERT INTO {} ({},status,result_url,error_type,created_at,updated_at) VALUES ({},'queued','','',now(),now()) "
                        "ON CONFLICT (external_ref) DO UPDATE SET scheduled_for=EXCLUDED.scheduled_for,updated_at=now() "
                        "WHERE {}.status='queued' AND {} RETURNING status").format(table, names, placeholders, table, same)
    row = conn.execute(statement, tuple(values[c] for c in columns)).fetchone()
    if row:
        return {"status": row["status"]}
    row = conn.execute(sql.SQL("SELECT {},status FROM {} WHERE external_ref=%s").format(sql.SQL(",").join(map(sql.Identifier, fields)), table), (values["external_ref"],)).fetchone()
    if row is None or any(row[f] != values[f] for f in fields):
        raise PayloadConflict("reference_payload_conflict")
    return {"status": row["status"]}


def handle(url, data):
    kind, operation, values = validate(data)
    # Validation finishes before a connection. A commit completes before success.
    options = "-c statement_timeout=5000 -c lock_timeout=1000"
    if operation == "status":
        options += " -c default_transaction_read_only=on"
    with psycopg.connect(url, connect_timeout=3, options=options, row_factory=dict_row) as conn:
        result = execute(conn, kind, operation, values)
    return result
