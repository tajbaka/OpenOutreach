"""Both actual JavaScript consumers -> loopback HTTP -> scoped roles -> test SQL."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

import pytest
from waitress import create_server

from outreach_gateway.app import App, Config
from outreach_gateway.relay import KEYS


def test_social_and_status_clients_over_http(local_postgres):
    social_root = os.environ.get("GATEWAY_TEST_SOCIAL_REPO")
    status_root = os.environ.get("GATEWAY_TEST_STATUS_REPO")
    node = shutil.which("node")
    if not social_root or not status_root or not node:
        pytest.skip("Set both consumer repo paths and provide Node for cross-repo HTTP test")
    script = r'''
import assert from "node:assert/strict";
import fs from "node:fs";
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const { gatewayConfig, openOutreachGateway } = await import(input.socialModule);
const { readEmailHeartbeats } = await import(input.statusModule);
const fetcher = (url, options) => fetch(url.replace("https://gateway.example.test", input.base), options);
const oo = openOutreachGateway(gatewayConfig(input.env), fetcher);
const common = { operator: "Arian", commentary: "Exact approved copy\n\nCafé 🦉", scheduledFor: "2027-01-01T12:00:00Z" };
for (const [kind, table] of [["repost", oo], ["post", oo.posts]]) {
  const externalRef = "cross-repo-" + kind;
  const task = { ...common, externalRef, ...(kind === "repost" ? {postUrl:"https://www.linkedin.com/feed/update/urn:li:activity:7000000000000000001/"}: {}) };
  assert.equal(await table.put(task), "queued");
  assert.equal(await table.put({...task, scheduledFor:"2027-01-02T12:00:00Z"}), "queued");
  await assert.rejects(table.put({...task, commentary:"different"}), /different content/);
  assert.equal((await table.status([externalRef])).get(externalRef).status, "queued");
  assert.equal(await table.cancel(externalRef), "skipped");
  assert.equal(await table.put(task), "skipped");
}
const rows = await readEmailHeartbeats(input.env, fetcher);
assert.ok(rows.every(row => row.runtime_mode === "email_only"));
await assert.rejects(readEmailHeartbeats({...input.env, OUTREACH_GATEWAY_STATUS_KEY:input.env.OUTREACH_GATEWAY_SOCIAL_KEY},fetcher), /HTTP 401/);
await assert.rejects(openOutreachGateway({...gatewayConfig(input.env),key:input.env.OUTREACH_GATEWAY_STATUS_KEY},fetcher).posts.put({...common,externalRef:"must-not-create"}), /HTTP 401/);
console.log("Cross-repo synthetic HTTP/SQL contract passed");
'''
    config = Config.from_env(local_postgres["env"])
    app = App(config)
    server = create_server(app, host="127.0.0.1", port=0, threads=4, asyncore_loop_timeout=0.1)
    closing = threading.Event()
    def run_server():
        try:
            server.run()
        except OSError as exc:
            if not (closing.is_set() and getattr(exc, "winerror", None) == 10038):
                raise
    worker = threading.Thread(target=run_server, daemon=True)
    worker.start()
    try:
        payload = {"base": "http://127.0.0.1:" + server.effective_port,
                   "socialModule": (Path(social_root) / "src/openoutreach-gateway.mjs").as_uri(),
                   "statusModule": (Path(status_root) / "lib/openoutreach.ts").as_uri(),
                   "env": {"OUTREACH_GATEWAY_MODE": "relay", "OUTREACH_GATEWAY_URL": "https://gateway.example.test",
                           KEYS["social"]: config.keys["social"], KEYS["status"]: config.keys["status"]}}
        result = subprocess.run([node, "--experimental-strip-types", "--input-type=module", "-e", script],
                                input=json.dumps(payload), text=True, capture_output=True, timeout=30,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        assert result.returncode == 0, result.stderr
        assert "contract passed" in result.stdout
    finally:
        closing.set()
        server.close()
        worker.join(timeout=3)
        app.close()
