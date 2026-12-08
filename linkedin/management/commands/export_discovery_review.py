"""Export saved candidates for operator-led Codex review; never change CRM state."""
import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from linkedin.models import LinkedInDiscoveryLead
from linkedin.operators import resolve_operator


class Command(BaseCommand):
    help = "Export a private, read-only discovery snapshot for Codex review."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--after-id", type=int, default=0)
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--output", type=Path, required=True)

    def handle(self, *args, **options):
        operator = resolve_operator(options["operator"])
        if not operator or options["after_id"] < 0 or not 1 <= options["limit"] <= 500:
            raise CommandError("Use a nonblank operator, nonnegative after-id and limit 1–500.")
        rows = list(LinkedInDiscoveryLead.objects.filter(
            stored_by_operator=operator, pk__gt=options["after_id"],
        ).order_by("pk").values(
            "id", "public_identifier", "linkedin_url", "full_name", "headline",
            "company_name", "location", "potential_icp", "profile_data",
            "stored_by_operator", "created_at", "updated_at", "last_profiled_at",
        )[:options["limit"]])
        snapshot = {
            "schema_version": 1,
            "exported_at": timezone.now().isoformat(),
            "operator": operator,
            "after_id": options["after_id"],
            "next_after_id": rows[-1]["id"] if rows else options["after_id"],
            "candidates": rows,
        }
        output = options["output"]
        # Exclusive creation also refuses an existing symlink. Never overwrite
        # a previous review's evidence or expose profiles on stdout.
        try:
            output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(snapshot, stream, indent=2, default=str)
                stream.write("\n")
        except OSError as exc:
            raise CommandError("Cannot create new private output file; use a new writable path.") from exc
        self.stdout.write(f"Exported {len(rows)} candidate(s); database unchanged.")
