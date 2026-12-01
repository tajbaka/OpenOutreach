#!/usr/bin/env python3
"""Small repo-key client for Cal.com settings. PATCH previews unless --apply."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from dotenv import dotenv_values
import requests


ROOT = Path(__file__).resolve().parents[3]
BASE = "https://api.cal.com/v2"


def endpoint_version(path: str, method: str) -> str | None:
    if path == "/me":
        return None
    match = re.fullmatch(r"/(schedules|event-types)(?:/([1-9][0-9]*))?", path)
    if not match or (method == "PATCH" and not match.group(2)):
        raise ValueError("Use /me, /schedules[/ID] or /event-types[/ID]; PATCH needs an individual resource.")
    return "2024-06-11" if match.group(1) == "schedules" else "2026-06-12"


def request(session, method, path, version=None, *, query=None, payload=None):
    headers = {"cal-api-version": version} if version else {}
    try:
        response = session.request(
            method, BASE + path, headers=headers, params=query, json=payload,
            timeout=(10, 30), allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Cal.com {method} transport failed ({type(exc).__name__}); read back before retrying a write.") from None
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"Cal.com {method} returned HTTP {response.status_code}; response body suppressed. No automatic retry.")
    try:
        result = response.json()
    except ValueError:
        raise RuntimeError(f"Cal.com {method} returned invalid JSON; read back before retrying a write.") from None
    if not isinstance(result, dict) or result.get("status") != "success" or "data" not in result:
        raise RuntimeError(f"Cal.com {method} did not return a successful data envelope. No automatic retry.")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", choices=("GET", "PATCH"))
    parser.add_argument("path")
    parser.add_argument("--query", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--body-file", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        version = endpoint_version(args.path, args.method)
    except ValueError as exc:
        parser.error(str(exc))
    if args.method == "GET" and (args.body_file or args.apply):
        parser.error("GET does not accept --body-file or --apply.")
    if args.method == "PATCH" and (not args.body_file or args.query):
        parser.error("PATCH requires --body-file and does not accept --query.")
    query = []
    for item in args.query:
        field, sep, value = item.partition("=")
        if not sep or not field or re.search(r"key|token|authorization|secret", field, re.I):
            parser.error("Query parameters must be non-credential KEY=VALUE pairs.")
        query.append((field, value))
    payload = None
    if args.body_file:
        try:
            payload = json.loads(args.body_file.read_text())
        except (OSError, ValueError):
            parser.error("Cannot read a JSON payload from --body-file.")
        if not isinstance(payload, dict) or not payload:
            parser.error("PATCH body must be a nonempty JSON object.")
    config = dotenv_values(ROOT / ".env")
    key = (config.get("CALCOM_API_KEY") or "").strip()
    if not key:
        parser.error("CALCOM_API_KEY is missing from the repo .env.")
    expected_id = (config.get("CALCOM_EXPECTED_USER_ID") or "").strip()
    if args.method == "PATCH" and not expected_id.isdecimal():
        parser.error("Set CALCOM_EXPECTED_USER_ID to the verified /me account ID before PATCH.")
    with requests.Session() as session:
        session.headers.update({"Authorization": f"Bearer {key}", "Accept": "application/json"})
        if args.method == "GET":
            result = request(session, "GET", args.path, version, query=query)
        else:
            owner = request(session, "GET", "/me")["data"]
            if str(owner.get("id")) != expected_id:
                raise RuntimeError("Cal.com account does not match CALCOM_EXPECTED_USER_ID; no PATCH performed.")
            before = request(session, "GET", args.path, version)["data"]
            if not isinstance(before, dict):
                raise RuntimeError("Expected one settings object; no PATCH performed.")
            result = {
                "mode": "apply" if args.apply else "preview",
                "owner": {field: owner.get(field) for field in ("id", "name", "username")},
                "path": args.path,
                "before": {field: before.get(field) for field in payload},
                "patch": payload,
            }
            if args.apply:
                request(session, "PATCH", args.path, version, payload=payload)
                result["readback"] = request(session, "GET", args.path, version)["data"]
                result["verification"] = "Inspect fields; normalized/write-only values may need a dedicated read endpoint."
        print(json.dumps(result, indent=2, ensure_ascii=False).replace(key, "[REDACTED]"))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
