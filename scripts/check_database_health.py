"""Print only aggregate SQL connectivity evidence. No Django/worker startup."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from linkedin.database_health import probe_database


def main():
    samples = []
    for index in range(3):
        if index:
            time.sleep(1)
        samples.append(probe_database())
    failures = [sample for sample in samples if sample["outcome"] != "success"]
    print(json.dumps({
        "checked_at": samples[-1]["checked_at"],
        "outcome": "failed" if failures else "success",
        "reason": failures[0]["reason"] if failures else "sql_verified",
        "successful_checks": len(samples) - len(failures),
        "checks": len(samples),
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Fatal probe/configuration errors must fail, but raw libpq exception
        # text can contain credentials. The collector treats nonzero as unknown.
        print(json.dumps({"outcome": "unknown", "reason": "probe_error"}))
        raise SystemExit(1)
