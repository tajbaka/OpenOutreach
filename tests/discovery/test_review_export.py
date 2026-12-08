import json
import stat
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext

from linkedin.models import LinkedInDiscoveryLead


def candidate(identifier, operator="Arian", **kwargs):
    return LinkedInDiscoveryLead.objects.create(
        public_identifier=identifier,
        linkedin_url=f"https://www.linkedin.com/in/{identifier}/",
        stored_by_operator=operator,
        stored_by_account_username="test-sender",
        **kwargs,
    )


@pytest.mark.django_db
def test_private_paginated_export_is_read_only_and_operator_scoped(tmp_path):
    first = candidate("first", potential_icp="Historical", profile_data={"headline": "Evidence"})
    candidate("different-operator", operator="Chuka")
    second = candidate("second", profile_data={"discovery_collection": {"review_status": "unreviewed"}})
    before = list(LinkedInDiscoveryLead.objects.order_by("pk").values())
    output = tmp_path / "new" / "candidates.json"
    stdout = StringIO()
    with CaptureQueriesContext(connection) as queries:
        call_command("export_discovery_review", operator="Arian", limit=1,
                     output=output, stdout=stdout)
    assert all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries)
    data = json.loads(output.read_text())
    assert [row["id"] for row in data["candidates"]] == [first.pk]
    assert data["candidates"][0]["potential_icp"] == "Historical"
    assert data["candidates"][0]["profile_data"] == {"headline": "Evidence"}
    assert data["next_after_id"] == first.pk
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert "Evidence" not in stdout.getvalue()
    next_output = tmp_path / "page-2.json"
    call_command("export_discovery_review", operator="Arian", after_id=data["next_after_id"],
                 output=next_output, stdout=StringIO())
    assert [row["id"] for row in json.loads(next_output.read_text())["candidates"]] == [second.pk]
    assert list(LinkedInDiscoveryLead.objects.order_by("pk").values()) == before


@pytest.mark.django_db
def test_export_refuses_existing_file_and_symlink(tmp_path):
    target = tmp_path / "previous.json"
    target.write_text("preserve previous review")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    for output in (target, link):
        with pytest.raises(CommandError, match="new private output"):
            call_command("export_discovery_review", operator="Arian", output=output)
    assert target.read_text() == "preserve previous review"


@pytest.mark.django_db
def test_export_resolves_eddy_and_handles_empty_page(tmp_path):
    row = candidate("eddy-candidate", operator="Chuka")
    output = tmp_path / "empty.json"
    call_command("export_discovery_review", operator="Eddy", after_id=row.pk,
                 output=output, stdout=StringIO())
    data = json.loads(output.read_text())
    assert data["operator"] == "Chuka"
    assert data["candidates"] == []
    assert data["next_after_id"] == row.pk


@pytest.mark.parametrize("options", [
    {"operator": " "}, {"limit": 0}, {"limit": 501}, {"after_id": -1},
])
def test_export_rejects_invalid_bounds(tmp_path, options):
    output = tmp_path / "invalid.json"
    with pytest.raises(CommandError):
        call_command("export_discovery_review", **{"operator": "Arian", **options}, output=output)
    assert not output.exists()
