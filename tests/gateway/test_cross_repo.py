"""Actual Status Checker client -> loopback HTTP -> scoped roles -> test SQL."""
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


def test_status_client_over_http(local_postgres):
    status_root = os.environ.get("GATEWAY_TEST_STATUS_REPO")
    node = shutil.which("node")
    if not status_root or not node:
        pytest.skip("Set GATEWAY_TEST_STATUS_REPO and provide Node for cross-repo HTTP test")
    script = r'''
import assert from "node:assert/strict";
import fs from "node:fs";
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const { readEmailHeartbeats } = await import(input.statusModule);
const fetcher = (url, options) => fetch(url.replace("https://gateway.example.test", input.base), options);
const rows = await readEmailHeartbeats(input.env, fetcher);
assert.ok(rows.every(row => row.runtime_mode === "email_only"));
await assert.rejects(readEmailHeartbeats({...input.env, OUTREACH_GATEWAY_STATUS_KEY:input.env.OUTREACH_GATEWAY_HEALTH_KEY},fetcher), /HTTP 401/);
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
                   "statusModule": (Path(status_root) / "lib/openoutreach.ts").as_uri(),
                   "env": {"OUTREACH_GATEWAY_MODE": "relay", "OUTREACH_GATEWAY_URL": "https://gateway.example.test",
                           KEYS["health"]: config.keys["health"], KEYS["status"]: config.keys["status"]}}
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
