"""Non-mutating public HTTPS checks. Credentials are read from a private file."""
import argparse
import json
from pathlib import Path
import sys

import httpx
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from outreach_gateway.relay import origin_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--expected-release", required=True)
    parser.add_argument("--origin", action="store_true", help="Probe the Mac HTTPS origin instead of Vercel")
    parser.add_argument("--integrations", nargs="+", choices=("slack", "social", "status"), default=["slack"])
    args = parser.parse_args()
    base = origin_url(args.base_url)
    values = dotenv_values(args.env_file, interpolate=False)
    key = values.get("OUTREACH_GATEWAY_HEALTH_KEY", "")
    if len(key) < 32:
        parser.error("Private file must contain a strong health credential")
    health = "/v1/health" if args.origin else "/api/gateway_health"
    results = []
    with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
        response = client.get(base + health)
        results.append({"check": "anonymous_health_denied", "passed": response.status_code == 401})
        response = client.get(base + health, headers={"Authorization": "Bearer " + key})
        payload = response.json() if response.status_code == 200 else {}
        results.append({"check": "authenticated_database_health", "passed": response.status_code == 200
                        and payload.get("ok") is True and payload.get("database_roles_restricted") is True
                        and set(args.integrations).issubset(payload.get("checked", []))
                        and payload.get("release") == args.expected_release})
        if args.origin:
            for name in ("slack/interactions",):
                response = client.post(base + "/v1/" + name, headers={"Authorization": "Bearer " + key}, content=b"{}")
                results.append({"check": "health_key_cannot_write_" + name.split("/")[0], "passed": response.status_code == 401})
            response = client.post(base + "/v1/campaigns", headers={"Authorization": "Bearer " + key}, json={})
            results.append({"check": "campaign_endpoint_absent", "passed": response.status_code == 404})
            response = client.post(base + "/v1/rb2b/intake", headers={"Authorization": "Bearer " + key}, json={})
            results.append({"check": "retired_rb2b_route_absent", "passed": response.status_code == 404})
            if "social" in args.integrations:
                response = client.post(base + "/v1/social/queue", headers={"Authorization": "Bearer " + key}, json={})
                results.append({"check": "health_key_cannot_write_social", "passed": response.status_code == 401})
            if "status" in args.integrations:
                response = client.get(base + "/v1/status/heartbeats", headers={"Authorization": "Bearer " + key})
                results.append({"check": "health_key_cannot_read_status", "passed": response.status_code == 401})
        else:
            response = client.post(base + "/api/slack_enrich", content=b"payload=%7B%7D")
            results.append({"check": "unsigned_slack_denied", "passed": response.status_code == 401})
            response = client.post(base + "/api/rb2b_webhook", json={})
            results.append({"check": "rb2b_discontinued", "passed": response.status_code == 410})
    print(json.dumps({"checks": results, "outreach_actions": 0}, indent=2))
    return 0 if all(item["passed"] for item in results) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (httpx.HTTPError, ValueError):
        raise SystemExit("Probe failed: transport or invalid response; no automatic retries performed.") from None
