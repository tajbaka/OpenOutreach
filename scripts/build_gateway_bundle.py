"""Build a small, credential-free source bundle using an explicit file allowlist."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
SUPPORT = ("linkedin/calendar_links.py", "linkedin/feed_slack_status.py", "linkedin/feed_like_slack_status.py")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory, never overwritten")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error("Output already exists")
    paths = [ROOT / path for path in SUPPORT]
    paths += list((ROOT / "api").glob("*.py")) + list((ROOT / "outreach_gateway").glob("*.py"))
    paths += [ROOT / path for path in ("api/requirements.txt", "requirements/slack.txt", "requirements/gateway.txt", "vercel.json")]
    output.mkdir(parents=True)
    manifest = {}
    for source in sorted(paths):
        relative = source.relative_to(ROOT)
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        manifest[relative.as_posix()] = hashlib.sha256(target.read_bytes()).hexdigest()
    (output / "source-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Created {len(manifest)} source files in {output}; no environment files or private artifacts included.")


if __name__ == "__main__":
    main()
