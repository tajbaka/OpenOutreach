"""Install this release as a separate user launchd job; preview by default."""
import argparse
import os
from pathlib import Path
import plistlib
import subprocess
import sys

LABEL = "io.boundera.outreach-gateway"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("Run on the database Mac in the dedicated gateway environment")
    root = Path(__file__).resolve().parents[1]
    env_file = args.env_file.resolve(strict=True)
    if env_file.stat().st_mode & 0o077:
        parser.error("The private gateway environment file must have mode 0600")
    plist = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    logs = Path.home() / "Library/Logs" / LABEL
    config = {"Label": LABEL, "WorkingDirectory": str(root),
              "ProgramArguments": [sys.executable, "-m", "outreach_gateway", "--env-file", str(env_file), "--port", str(args.port)],
              "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10,
              "ExitTimeOut": 150, "Umask": 0o077,
              "StandardOutPath": str(logs / "stdout.log"), "StandardErrorPath": str(logs / "stderr.log")}
    if not args.apply:
        print(plistlib.dumps(config).decode())
        return
    if plist.exists():
        parser.error("A gateway job already exists; inspect its release and drain it before an upgrade")
    # No role creation, no secret output, and no worker commands.
    subprocess.run([sys.executable, "-m", "outreach_gateway", "--env-file", str(env_file), "--check"], cwd=root, check=True)
    logs.mkdir(mode=0o700, parents=True, exist_ok=True)
    plist.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(plist, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        plistlib.dump(config, stream)
    subprocess.run(["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)], check=True)
    print("Installed gateway launch agent. Verify HTTPS health before switching Vercel.")


if __name__ == "__main__":
    main()
