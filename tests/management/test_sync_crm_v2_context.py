from __future__ import annotations

import io
import json
from datetime import timedelta
from unittest.mock import MagicMock, Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.db.backends.postgresql.base import DatabaseWrapper
from django.utils import timezone
from psycopg import OperationalError as PsycopgOperationalError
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


@pytest.fixture
def dropped_phase_connection(startup_pipeline, monkeypatch):
    """Use Django's real SELECT 1 probe/close path with synthetic transports."""
    _database, sleep, events, phases = startup_pipeline
    database = DatabaseWrapper({"AUTOCOMMIT": True, "OPTIONS": {}}, alias="phase-test")
    database.autocommit = True
    transports = []
    dead = set()

    def connect():
        transport = MagicMock()

        def execute(*_args, **_kwargs):
            if transport in dead:
                raise PsycopgOperationalError("private dropped socket details")

        transport.cursor.return_value.__enter__.return_value.execute.side_effect = execute
        transports.append(transport)
        database.connection = transport

    connector = Mock(side_effect=connect)
    monkeypatch.setattr(database, "connect", connector)
    monkeypatch.setattr(command_module, "connection", database)

    def granola(**_kwargs):
        # Like the first sync-state SELECT in the observed failure, this fails
        # on a dropped socket. Merely calling ensure_connection cannot fix it.
        database.ensure_connection()
        with database.connection.cursor() as cursor:
            cursor.execute("SELECT synthetic_sync_state")
        events.append("granola")
        return {"status": "success", "source_available": True}

    phases[-1].side_effect = granola
    return database, connector, transports, dead, sleep, events, phases


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("failed_before", ["email_first", "granola"])
@pytest.mark.parametrize("timeouts", [0, 2])
def test_dropped_socket_between_phases_recovers_without_replay(
    dropped_phase_connection, capsys, apply, failed_before, timeouts,
):
    database, connector, transports, dead, sleep, events, phases = dropped_phase_connection
    preceding_phase = phases[0 if failed_before == "email_first" else 2]
    original = preceding_phase.side_effect

    def drop_after_phase(*args, **kwargs):
        result = original(*args, **kwargs)
        dead.add(database.connection)
        reconnect = connector.side_effect
        remaining = timeouts

        def delayed_reconnect():
            nonlocal remaining
            if remaining:
                remaining -= 1
                raise ConnectionTimeout("private timeout details")
            reconnect()

        connector.side_effect = delayed_reconnect
        return result

    preceding_phase.side_effect = drop_after_phase

    call_command("sync_crm_v2_context", apply=apply)

    output = capsys.readouterr()
    report = json.loads(output.out)
    assert report["database_phase_checks"][failed_before] == {
        "status": "ready", "attempts": timeouts + 1, "reconnected": True,
    }
    assert report["granola"]["source_available"] is True
    assert events == ["gmail", "candidates", "email_first", "granola"]
    assert all(phase.call_count == 1 for phase in phases)
    assert connector.call_count == timeouts + 2
    transports[0].close.assert_called_once()
    transports[1].close.assert_not_called()
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)][:timeouts]
    assert "private" not in output.out + output.err


def test_dropped_connection_before_relink_preserves_new_leads_and_phase_count(
    dropped_phase_connection, capsys,
):
    database, connector, _transports, dead, _sleep, _events, phases = dropped_phase_connection
    original = phases[2].side_effect

    def create_then_drop(*args, **kwargs):
        result = original(*args, **kwargs)
        result.created_lead_ids = [123]
        dead.add(database.connection)
        return result

    phases[2].side_effect = create_then_drop
    call_command("sync_crm_v2_context", apply=True)

    report = json.loads(capsys.readouterr().out)
    assert report["database_phase_checks"]["gmail_relink"]["reconnected"] is True
    assert connector.call_count == 2
    assert [phase.call_count for phase in phases] == [2, 1, 1, 1]
    assert phases[0].call_args_list[0].kwargs["skip_unmapped_discovery"] is False
    assert phases[0].call_args_list[1].kwargs["skip_unmapped_discovery"] is True


@pytest.mark.parametrize("failure", ["timeout", "authentication", "query"])
def test_failed_phase_reconnect_still_blocks_granola_without_coverage(
    dropped_phase_connection, capsys, failure,
):
    database, connector, transports, dead, sleep, _events, phases = dropped_phase_connection
    original = phases[2].side_effect
    cause = (
        ConnectionTimeout("private timeout details") if failure == "timeout"
        else InvalidPassword("private authentication details")
    )
    error = _startup_error(cause) if failure != "query" else OperationalError("query failed")

    def drop_after_email_first(*args, **kwargs):
        result = original(*args, **kwargs)
        dead.add(database.connection)
        connector.side_effect = error
        return result

    phases[2].side_effect = drop_after_email_first

    with pytest.raises(CommandError if failure == "timeout" else OperationalError) as caught:
        call_command("sync_crm_v2_context", apply=True)

    assert [phase.call_count for phase in phases] == [1, 1, 1, 0]
    assert connector.call_count == (4 if failure == "timeout" else 2)
    assert sleep.call_count == (2 if failure == "timeout" else 0)
    transports[0].close.assert_called_once()
    output = capsys.readouterr()
    assert output.out == ""  # No Granola success or source-coverage claim.
    if failure == "timeout":
        assert "granola did not start" in str(caught.value)
        assert "private" not in str(caught.value) + output.err
    else:
        assert caught.value is error


@pytest.mark.parametrize("atomic", [False, True])
def test_dropped_connection_in_transaction_is_never_discarded(
    dropped_phase_connection, atomic,
):
    database, connector, transports, dead, sleep, _events, phases = dropped_phase_connection
    original = phases[2].side_effect

    def drop_in_transaction(*args, **kwargs):
        result = original(*args, **kwargs)
        dead.add(database.connection)
        database.in_atomic_block = atomic
        database.autocommit = False
        return result

    phases[2].side_effect = drop_in_transaction

    with pytest.raises(CommandError, match="refusing to reconnect"):
        call_command("sync_crm_v2_context", apply=True)

    assert connector.call_count == 1
    transports[0].close.assert_not_called()
    phases[-1].assert_not_called()
    sleep.assert_not_called()


def test_connection_loss_inside_granola_is_never_replayed(
    dropped_phase_connection, capsys,
):
    database, connector, transports, dead, sleep, _events, phases = dropped_phase_connection
    original = phases[-1].side_effect

    def fail_after_probe(**kwargs):
        dead.add(database.connection)
        return original(**kwargs)

    phases[-1].side_effect = fail_after_probe

    with pytest.raises(PsycopgOperationalError):
        call_command("sync_crm_v2_context", apply=True)

    assert all(phase.call_count == 1 for phase in phases)
    assert connector.call_count == 1
    transports[0].close.assert_not_called()
    sleep.assert_not_called()
    assert capsys.readouterr().out == ""


def test_missing_connection_inside_atomic_block_is_not_reopened(dropped_phase_connection):
    database, connector, _transports, _dead, sleep, _events, _phases = dropped_phase_connection
    database.in_atomic_block = True

    with pytest.raises(CommandError, match="refusing to reconnect"):
        command_module._prepare_database_phase(io.StringIO(), phase="granola")

    connector.assert_not_called()
    sleep.assert_not_called()
