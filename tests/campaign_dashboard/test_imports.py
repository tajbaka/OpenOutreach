import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(bool(os.environ.get("CAMPAIGN_QA_RUN")), reason="the isolated harness forbids subprocesses")
def test_dashboard_modules_do_not_load_django():
    code = (
        "import sys; import campaign_dashboard.local, campaign_dashboard.http; "
        "bad = [m for m in sys.modules if m == 'django' or m.startswith('django.')]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0
