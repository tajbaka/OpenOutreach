from __future__ import annotations

import json
from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.utils import timezone
from psycopg.errors import ConnectionTimeout, InvalidPassword

from crm.models import Lead, Meeting, MeetingNote, MeetingNoteSyncState
from linkedin.management.commands import sync_crm_v2_context as command_module


pytestmark = pytest.mark.django_db


def _candidate():
    return {
        "account_key": "arian_boundera",
        "email": "person@safe-company.example",
        "display_name": "Safe Person",
        "domain": "safe-company.example",
        "last_inbound_at": (timezone.now() - timedelta(days=1)).isoformat(),
        "latest_thread_id": "arian_boundera:thread-safe-company",
        "thread_count": 1,
    }


def test_default_context_command_is_no_write(monkeypatch, capsys):
    monkeypatch.setattr(
        command_module,
        "_private_discovery_candidates",
        lambda: [_candidate()],
    )

    call_command(
        "sync_crm_v2_context",
        "--skip-gmail-refresh",
        "--skip-granola",
    )

    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["mode"] == "dry-run"
    assert payload["email_first"]["counts"]["created"] == 1
    assert Lead.objects.count() == 0


def test_apply_relinks_gmail_only_when_a_safe_lead_is_created(
    monkeypatch,
    capsys,
):
    monkeypatch.setattr(
        command_module,
        "_private_discovery_candidates",
        lambda: [_candidate()],
    )
    calls = []

    def fake_gmail(**kwargs):
        calls.append(kwargs)
        return {"status": "refreshed"}

    monkeypatch.setattr(command_module, "_run_gmail_context", fake_gmail)

    call_command(
        "sync_crm_v2_context",
        "--apply",
        "--skip-gmail-refresh",
        "--skip-granola",
    )

    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["email_first"]["counts"]["created"] == 1
    assert Lead.objects.count() == 1
    assert len(calls) == 1
    assert calls[0]["skip_unmapped_discovery"] is True
    assert calls[0]["skip_notes"] is True


def test_repeat_is_idempotent_and_skips_second_gmail_pass(monkeypatch, capsys):
    candidate = _candidate()
    monkeypatch.setattr(
        command_module,
        "_private_discovery_candidates",
        lambda: [candidate],
    )
    call_command(
        "sync_crm_v2_context",
        "--apply",
        "--skip-gmail-refresh",
        "--skip-granola",
    )
    capsys.readouterr()
    calls = []
    monkeypatch.setattr(
        command_module,
        "_run_gmail_context",
        lambda **kwargs: calls.append(kwargs) or {"status": "refreshed"},
    )

    call_command(
        "sync_crm_v2_context",
        "--apply",
        "--skip-gmail-refresh",
        "--skip-granola",
    )

    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["email_first"]["counts"]["existing"] == 1
    assert calls == []
    assert Lead.objects.count() == 1


def test_successful_apply_note_scan_records_fresh_gemini_state(monkeypatch):
    monkeypatch.setattr(command_module, "call_command", lambda *args, **kwargs: None)

    result = command_module._run_gmail_context(
        apply=True,
        since_days=365,
        skip_unmapped_discovery=False,
        skip_notes=False,
    )

    state = MeetingNoteSyncState.objects.get(source=MeetingNote.Source.GEMINI)
    assert result["status"] == "refreshed"
    assert state.status == MeetingNoteSyncState.Status.SUCCESS
    assert state.last_attempt_at is not None
    assert state.last_success_at is not None
    assert state.last_error_kind == ""
    assert state.last_error_message == ""


def test_relink_without_note_scan_does_not_claim_gemini_freshness(monkeypatch):
    monkeypatch.setattr(command_module, "call_command", lambda *args, **kwargs: None)

    command_module._run_gmail_context(
        apply=True,
        since_days=365,
        skip_unmapped_discovery=True,
        skip_notes=True,
    )

    assert not MeetingNoteSyncState.objects.filter(
        source=MeetingNote.Source.GEMINI,
    ).exists()


@pytest.mark.parametrize("apply", [False, True])
def test_scheduled_context_skips_gemini_and_preserves_historical_notes(
    monkeypatch, apply,
):
    old_time = timezone.now() - timedelta(days=30)
    lead = Lead.objects.create(
        linkedin_url="https://www.linkedin.com/in/historical-note-test/",
    )
    meeting = Meeting.objects.create(
        source=Meeting.Source.GOOGLE_CALENDAR,
        external_id="historical-event",
        lead=lead,
        start_at=old_time,
        gemini_doc_id="historical-doc",
        gemini_notes_raw="Previously imported Gemini notes",
        gemini_notes_fetched_at=old_time,
    )
    note = MeetingNote.objects.create(
        source=MeetingNote.Source.GEMINI,
        external_id="historical-doc",
        meeting=meeting,
        content="Previously imported Gemini notes",
        detail_status=MeetingNote.DetailStatus.COMPLETE,
    )
    state = MeetingNoteSyncState.objects.create(
        source=MeetingNote.Source.GEMINI,
        status=MeetingNoteSyncState.Status.SUCCESS,
        last_success_at=old_time,
    )
    before = [
        model.objects.filter(pk=row.pk).values().get()
        for model, row in ((Meeting, meeting), (MeetingNote, note), (MeetingNoteSyncState, state))
    ]
    gmail_calls = []
    granola_calls = []
    monkeypatch.setattr(command_module, "_private_discovery_candidates", lambda: [])
    monkeypatch.setattr(
        command_module, "call_command",
        lambda *args, **kwargs: gmail_calls.append((args, kwargs)),
    )
    monkeypatch.setattr(
        command_module, "_sync_granola",
        lambda **kwargs: granola_calls.append(kwargs) or {"status": "success"},
    )

    call_command("sync_crm_v2_context", apply=apply)

    assert len(gmail_calls) == 1
    args, kwargs = gmail_calls[0]
    assert args == ("sync_gmail_context",)
    assert kwargs["skip_notes"] is True
    assert kwargs.get("skip_threads", False) is False
    assert kwargs["skip_unmapped_discovery"] is False
    assert kwargs["dry_run"] is not apply
    assert len(granola_calls) == 1
    assert granola_calls[0]["apply"] is apply
    after = [
        model.objects.filter(pk=row.pk).values().get()
        for model, row in ((Meeting, meeting), (MeetingNote, note), (MeetingNoteSyncState, state))
    ]
    assert after == before


def _startup_error(cause):
    error = OperationalError("private connection details")
    error.__cause__ = cause
    return error


@pytest.fixture
def startup_pipeline(monkeypatch):
    events = []
    database = Mock()
    monkeypatch.setattr(command_module, "connection", database)
    sleep = Mock()
    monkeypatch.setattr("time.sleep", sleep)

    def gmail(**_kwargs):
        # Model the first lead lookup: Django connects if startup has not yet
        # established a connection. A failure here must never replay ingestion.
        database.ensure_connection()
        events.append("gmail")
        return {"status": "refreshed"}

    gmail_phase = Mock(side_effect=gmail)
    candidates = Mock(side_effect=lambda: events.append("candidates") or [])
    email_first = Mock(
        side_effect=lambda *_args, **_kwargs: events.append("email_first")
        or Mock(
            input_candidates=0, created_lead_ids=[],
            counts=lambda: {}, issue_counts=lambda: {},
        )
    )
    granola = Mock(
        side_effect=lambda **_kwargs: events.append("granola")
        or {"status": "success"}
    )
    monkeypatch.setattr(command_module, "_run_gmail_context", gmail_phase)
    monkeypatch.setattr(command_module, "_private_discovery_candidates", candidates)
    monkeypatch.setattr(command_module, "apply_email_first_leads", email_first)
    monkeypatch.setattr(command_module, "dry_run_email_first_leads", email_first)
    monkeypatch.setattr(command_module, "_sync_granola", granola)
    return database, sleep, events, (gmail_phase, candidates, email_first, granola)


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("timeouts", [0, 1, 2])
def test_startup_timeouts_recover_before_running_each_phase_once(
    startup_pipeline, capsys, apply, timeouts,
):
    database, sleep, events, phases = startup_pipeline
    database.ensure_connection.side_effect = [
        _startup_error(ConnectionTimeout("private timeout details")),
    ] * timeouts + [
        None,
        None,  # The first lead lookup uses the established connection.
    ]

    call_command("sync_crm_v2_context", apply=apply)

    output = capsys.readouterr()
    report = json.loads(output.out)
    assert report["database"] == {"status": "ready", "attempts": timeouts + 1}
    assert events == ["gmail", "candidates", "email_first", "granola"]
    assert all(phase.call_count == 1 for phase in phases)
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)][:timeouts]
    assert output.err.count("connection timed out") == timeouts
    assert "private" not in output.out + output.err


def test_startup_timeout_exhaustion_blocks_all_ingestion(startup_pipeline, capsys):
    database, sleep, events, phases = startup_pipeline
    database.ensure_connection.side_effect = _startup_error(
        ConnectionTimeout("private timeout details")
    )

    with pytest.raises(CommandError, match="after 3 attempts") as caught:
        call_command("sync_crm_v2_context", apply=True)

    assert database.ensure_connection.call_count == 3
    assert sleep.call_count == 2
    assert events == []
    assert all(phase.call_count == 0 for phase in phases)
    output = capsys.readouterr()
    assert output.out == ""  # No success/source-coverage report.
    assert "private" not in str(caught.value) + output.err


@pytest.mark.parametrize("error", [
    _startup_error(InvalidPassword("private authentication details")),
    OperationalError("connection timeout expired"),  # Text alone is not proof.
    ValueError("unexpected failure"),
])
def test_startup_does_not_retry_other_errors(startup_pipeline, error):
    database, sleep, events, phases = startup_pipeline
    database.ensure_connection.side_effect = error

    with pytest.raises(type(error)) as caught:
        call_command("sync_crm_v2_context", apply=True)

    assert caught.value is error
    assert database.ensure_connection.call_count == 1
    sleep.assert_not_called()
    assert events == []
    assert all(phase.call_count == 0 for phase in phases)


@pytest.mark.parametrize("failed_phase", range(4))
def test_timeout_after_startup_never_replays_ingestion(
    startup_pipeline, capsys, failed_phase,
):
    database, sleep, _events, phases = startup_pipeline
    error = _startup_error(ConnectionTimeout("private timeout details"))
    phases[failed_phase].side_effect = error

    with pytest.raises(OperationalError) as caught:
        call_command("sync_crm_v2_context", apply=True)

    assert caught.value is error
    assert [phase.call_count for phase in phases] == [
        int(index <= failed_phase) for index in range(4)
    ]
    sleep.assert_not_called()
    assert capsys.readouterr().out == ""
