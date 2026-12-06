import json
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from django.core.management import call_command
from django.db import OperationalError
from django.db.backends.postgresql.base import DatabaseWrapper
from django.db.models.query import QuerySet
from django.utils import timezone
from psycopg import OperationalError as DriverOperationalError
from psycopg.errors import ConnectionTimeout, InvalidPassword, QueryCanceled

from crm.models import (
    Account, Lead, Meeting, MeetingNote, MeetingNoteSyncState,
    MeetingParticipant, Opportunity, OpportunityContact,
)
from linkedin import granola_sync
from linkedin.management.commands import sync_crm_v2_context


MODELS = (Lead, Opportunity, OpportunityContact, Meeting, MeetingParticipant)


@pytest.fixture
def matcher_rows():
    lead = Lead.objects.create(
        first_name="Test", last_name="Contact", email="contact@example.test",
        linkedin_url="https://www.linkedin.com/in/synthetic-contact/",
    )
    account = Account.objects.create(name="<Company>", domain="example.test")
    opportunity = Opportunity.objects.create(account=account, name="Test opportunity")
    OpportunityContact.objects.create(opportunity=opportunity, lead=lead)
    meeting = Meeting.objects.create(
        source=Meeting.Source.GOOGLE_CALENDAR, external_id="synthetic-event",
        lead=lead, opportunity=opportunity, start_at=timezone.now(),
    )
    MeetingParticipant.objects.create(meeting=meeting, lead=lead)
    return lead, opportunity, meeting


@pytest.fixture
def read_database(monkeypatch):
    """Real PostgreSQL error wrapping/probes with no external DB connection."""
    database = DatabaseWrapper({"AUTOCOMMIT": True, "OPTIONS": {}}, alias="matcher-test")
    database.autocommit = True
    transports = []

    def connect():
        transport = MagicMock(closed=False)

        def execute(*_args, **_kwargs):
            if transport.closed:
                raise DriverOperationalError("private connection details")

        transport.cursor.return_value.execute.side_effect = execute
        transport.cursor.return_value.__enter__.return_value = transport.cursor.return_value
        database.connection = transport
        transports.append(transport)

    connector = Mock(side_effect=connect)
    monkeypatch.setattr(database, "connect", connector)
    monkeypatch.setattr(database, "create_cursor", lambda _name=None: database.connection.cursor())
    monkeypatch.setattr(granola_sync, "connection", database, raising=False)
    monkeypatch.setattr(sync_crm_v2_context, "connection", database)
    sleep = Mock()
    monkeypatch.setattr("time.sleep", sleep)
    database.ensure_connection()
    return database, transports, connector, sleep


def interrupt_read(monkeypatch, database, *, model, failures):
    original_iter = QuerySet.__iter__
    queries = defaultdict(list)

    def iterate(query):
        if query.model not in MODELS:
            yield from original_iter(query)
            return
        database.ensure_connection()
        assert database.is_usable()  # Even a successful phase check cannot prevent this.
        queries[query.model].append(query)
        if query.model is Lead and len(queries[Lead]) <= failures:
            yield Lead(pk=-1, first_name="Stale", last_name="Result", email="stale@example.test")
        yield from original_iter(query)
        if query.model is model and len(queries[model]) <= failures:
            # Fail after rows have been yielded, not just before executing SQL.
            database.connection.closed = True
            with database.cursor() as cursor:
                cursor.execute("SELECT synthetic_matcher_rows")

    monkeypatch.setattr(QuerySet, "__iter__", iterate)
    return queries


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("failures", [1, 2])
def test_matcher_rebuilds_every_index_after_partial_read(
    monkeypatch, matcher_rows, read_database, caplog, model, failures,
):
    database, transports, connector, sleep = read_database
    queries = interrupt_read(monkeypatch, database, model=model, failures=failures)
    matcher = granola_sync.GranolaNoteMatcher()
    lead, opportunity, meeting = matcher_rows

    assert matcher.database_read_retries == failures
    assert matcher.leads_by_email == {lead.email: [lead]}
    assert "stale result" not in matcher.leads_by_name
    assert matcher.opportunities_by_lead[lead.id] == {opportunity.id: opportunity}
    assert matcher.meetings_by_lead[lead.id] == {meeting.id: meeting}
    assert matcher.participant_pairs == {(meeting.id, lead.id)}
    assert len(queries[Lead]) == len(queries[model]) == failures + 1
    assert len({id(query) for query in queries[model]}) == failures + 1
    assert connector.call_count == failures + 1
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)][:failures]
    for transport in transports[:-1]:
        transport.close.assert_called_once()
    assert "private" not in caplog.text


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("failures", [2, 3])
def test_scheduled_sync_retries_only_matcher_and_preserves_coverage_on_exhaustion(
    monkeypatch, matcher_rows, read_database, capsys, failures, apply,
):
    database, _transports, connector, sleep = read_database
    previous = timezone.now()
    state = MeetingNoteSyncState.objects.create(
        source=MeetingNote.Source.GRANOLA, successful_watermark=previous,
        last_success_at=previous,
    )
    gmail = Mock(return_value={"status": "refreshed"})
    client = Mock(iter_notes=Mock(return_value=iter([])))
    monkeypatch.setattr(sync_crm_v2_context, "_run_gmail_context", gmail)
    monkeypatch.setattr(sync_crm_v2_context, "_private_discovery_candidates", lambda: [])
    monkeypatch.setattr("linkedin.granola.build_granola_client", lambda **_kw: SimpleNamespace(
        client=client, error=None,
    ))
    interrupt_read(monkeypatch, database, model=Meeting, failures=failures)
    saves = []
    original_save = MeetingNoteSyncState.save

    def save(instance, *args, **kwargs):
        saves.append(set(kwargs.get("update_fields", ())))
        return original_save(instance, *args, **kwargs)

    monkeypatch.setattr(MeetingNoteSyncState, "save", save)
    if failures == 3:
        with pytest.raises(OperationalError, match="after 3 attempts") as caught:
            call_command("sync_crm_v2_context", apply=apply)
        assert "private" not in str(caught.value)
        assert capsys.readouterr().out == ""
        state.refresh_from_db()
        assert state.successful_watermark == state.last_success_at == previous
        assert len(saves) == int(apply)  # Only last_attempt_at; no completion write.
    else:
        call_command("sync_crm_v2_context", apply=apply)
        report = json.loads(capsys.readouterr().out)
        assert report["granola"]["status"] == "success"
        assert report["granola"]["database_read_retries"] == 2
        assert report["database_phase_checks"]["granola"]["reconnected"] is False
        assert len(saves) == (2 if apply else 0)  # Attempt and completion, neither replayed.
    gmail.assert_called_once()
    client.iter_notes.assert_called_once()
    assert connector.call_count == 3
    assert sleep.call_count == 2


def test_note_write_failure_is_not_retried(monkeypatch, matcher_rows, read_database):
    database, _transports, connector, sleep = read_database
    previous = timezone.now()
    state = MeetingNoteSyncState.objects.create(
        source=MeetingNote.Source.GRANOLA, successful_watermark=previous,
        last_success_at=previous,
    )
    client = Mock(iter_notes=Mock(return_value=iter([{
        "id": "not_aaaaaaaaaaaaaa", "object": "note", "title": "Synthetic meeting",
        "created_at": previous.isoformat(), "updated_at": previous.isoformat(),
    }])))

    def fail_write(*_args, **_kwargs):
        database.connection.closed = True
        with database.cursor() as cursor:
            cursor.execute("INSERT synthetic_note")

    write = Mock(side_effect=fail_write)
    monkeypatch.setattr(granola_sync, "_metadata_note", write)
    with pytest.raises(OperationalError):
        granola_sync.sync_granola_meeting_notes(client=client)
    write.assert_called_once()
    client.iter_notes.assert_called_once()
    sleep.assert_not_called()
    assert connector.call_count == 1
    state.refresh_from_db()
    assert state.successful_watermark == state.last_success_at == previous


@pytest.mark.parametrize("kind", ["query", "auth", "atomic", "manual_transaction"])
@pytest.mark.parametrize("reader", ["matcher", "sync_state"])
def test_nonrecoverable_errors_never_discard_connection(monkeypatch, read_database, kind, reader):
    database, transports, connector, sleep = read_database
    error = OperationalError("private error")
    if kind == "query":
        error.__cause__ = QueryCanceled("private query")
    elif kind == "auth":
        error.__cause__ = InvalidPassword("private auth")
        database.connection.closed = True
    else:
        database.in_atomic_block = kind == "atomic"
        database.autocommit = False
        database.connection.closed = True
    query = Mock(side_effect=error)
    monkeypatch.setattr(QuerySet, "__iter__", query)
    with pytest.raises(OperationalError) as caught:
        if reader == "matcher":
            granola_sync.GranolaNoteMatcher()
        else:
            granola_sync.sync_granola_meeting_notes(client=None, dry_run=True)
    assert caught.value is error
    query.assert_called_once()
    transports[0].close.assert_not_called()
    assert connector.call_count == 1
    sleep.assert_not_called()


def test_typed_connection_timeout_during_reconnect_uses_same_budget(
    monkeypatch, matcher_rows, read_database,
):
    database, _transports, connector, sleep = read_database
    interrupt_read(monkeypatch, database, model=Meeting, failures=1)
    connect = connector.side_effect
    outcomes = iter([False, True])

    def reconnect():
        if not next(outcomes):
            raise ConnectionTimeout("private timeout")
        connect()

    connector.side_effect = reconnect
    matcher = granola_sync.GranolaNoteMatcher()
    assert matcher.database_read_retries == 2
    assert connector.call_count == 3
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)]


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("failures,matcher_failures", [(1, 0), (2, 0), (3, 0), (1, 1)])
def test_sync_state_read_recovers_after_phase_probe_without_replaying_work(
    monkeypatch, matcher_rows, read_database, capsys, caplog,
    apply, failures, matcher_failures,
):
    database, transports, connector, sleep = read_database
    previous = timezone.now()
    state = MeetingNoteSyncState.objects.create(
        source=MeetingNote.Source.GRANOLA, successful_watermark=previous,
        last_success_at=previous, last_attempt_at=previous,
    )
    gmail = Mock(return_value={"status": "refreshed"})
    client = Mock(iter_notes=Mock(return_value=iter([])))
    monkeypatch.setattr(sync_crm_v2_context, "_run_gmail_context", gmail)
    monkeypatch.setattr(sync_crm_v2_context, "_private_discovery_candidates", lambda: [])
    monkeypatch.setattr("linkedin.granola.build_granola_client", lambda **_kw: SimpleNamespace(
        client=client, error=None,
    ))
    if matcher_failures:
        interrupt_read(monkeypatch, database, model=Meeting, failures=matcher_failures)
    original_fetch = QuerySet._fetch_all
    queries = []

    def fetch(query):
        if query.model is not MeetingNoteSyncState or query._result_cache is not None:
            return original_fetch(query)
        database.ensure_connection()
        assert database.is_usable()  # The probe succeeded before the failed SELECT.
        queries.append(query)
        original_fetch(query)
        if len(queries) <= failures:
            database.connection.closed = True
            with database.cursor() as cursor:
                cursor.execute("SELECT synthetic_sync_state")

    saves = []
    original_save = MeetingNoteSyncState.save

    def save(instance, *args, **kwargs):
        saves.append(set(kwargs.get("update_fields", ())))
        return original_save(instance, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "_fetch_all", fetch)
    monkeypatch.setattr(MeetingNoteSyncState, "save", save)
    if failures == 3:
        with pytest.raises(OperationalError, match="after 3 attempts") as caught:
            call_command("sync_crm_v2_context", apply=apply)
        assert "private" not in str(caught.value)
        assert capsys.readouterr().out == ""
        assert saves == []
        client.iter_notes.assert_not_called()
    else:
        call_command("sync_crm_v2_context", apply=apply)
        report = json.loads(capsys.readouterr().out)
        assert report["granola"]["status"] == "success"
        assert report["granola"]["database_read_retries"] == failures + matcher_failures
        assert report["granola"]["watermark_before"] == previous.isoformat()
        assert report["database_phase_checks"]["granola"]["reconnected"] is False
        assert len(saves) == (2 if apply else 0)
        client.iter_notes.assert_called_once()
    gmail.assert_called_once()
    assert len(queries) == min(failures + 1, 3)
    assert len({id(query) for query in queries}) == len(queries)
    assert connector.call_count == min(failures + 1, 3) + matcher_failures
    assert [call.args for call in sleep.call_args_list] == (
        [(5,), (15,)][:failures] + [(5,)][:matcher_failures]
    )
    for transport in transports[:-1]:
        transport.close.assert_called_once()
    assert "private" not in caplog.text
    monkeypatch.setattr(QuerySet, "_fetch_all", original_fetch)
    state.refresh_from_db()
    if failures == 3 or not apply:
        assert state.successful_watermark == state.last_success_at == previous
        assert state.last_attempt_at == previous


@pytest.mark.parametrize("stage", ["create", "attempt", "completion"])
def test_sync_state_writes_are_never_retried(monkeypatch, read_database, stage):
    database, _transports, connector, sleep = read_database
    previous = timezone.now()
    if stage != "create":
        MeetingNoteSyncState.objects.create(
            source=MeetingNote.Source.GRANOLA, successful_watermark=previous,
            last_success_at=previous,
        )
    client = Mock(iter_notes=Mock(return_value=iter([])))
    original_save = MeetingNoteSyncState.save
    saves = []

    def save(instance, *args, **kwargs):
        fields = set(kwargs.get("update_fields", ()))
        saves.append(fields)
        if stage == "completion" and fields == {"last_attempt_at", "updated_at"}:
            return original_save(instance, *args, **kwargs)
        database.connection.closed = True
        with database.cursor() as cursor:
            cursor.execute("UPDATE synthetic_sync_state")

    monkeypatch.setattr(MeetingNoteSyncState, "save", save)
    with pytest.raises(OperationalError):
        granola_sync.sync_granola_meeting_notes(client=client)
    assert len(saves) == (2 if stage == "completion" else 1)
    assert client.iter_notes.call_count == int(stage == "completion")
    assert connector.call_count == 1
    sleep.assert_not_called()
    if stage == "create":
        assert not MeetingNoteSyncState.objects.exists()
    else:
        state = MeetingNoteSyncState.objects.get(source=MeetingNote.Source.GRANOLA)
        assert state.successful_watermark == state.last_success_at == previous


@pytest.mark.parametrize("dry_run", [False, True])
def test_first_sync_state_lookup_retries_connection_timeouts(monkeypatch, read_database, dry_run):
    database, _transports, connector, sleep = read_database
    database.close()
    connect = connector.side_effect
    attempts = iter([False, False, True])

    def reconnect():
        if not next(attempts):
            raise ConnectionTimeout("private connection details")
        connect()

    connector.side_effect = reconnect
    original_fetch = QuerySet._fetch_all

    def fetch(query):
        if query.model is MeetingNoteSyncState:
            database.ensure_connection()
        return original_fetch(query)

    monkeypatch.setattr(QuerySet, "_fetch_all", fetch)
    result = granola_sync.sync_granola_meeting_notes(client=None, dry_run=dry_run)
    assert result.status == MeetingNoteSyncState.Status.DISABLED
    assert result.counts()["database_read_retries"] == 2
    assert result.watermark_before is result.watermark_after is None
    assert connector.call_count == 4  # Initial fixture connection, then three attempts.
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)]
    assert MeetingNoteSyncState.objects.count() == int(not dry_run)


def test_sync_state_creation_retains_unique_source_race_guard(monkeypatch, read_database):
    previous = timezone.now()
    get_or_create = MeetingNoteSyncState.objects.get_or_create

    def competing_creation(**kwargs):
        # Another run creates the source after the read-only lookup found none.
        MeetingNoteSyncState.objects.create(
            source=MeetingNote.Source.GRANOLA,
            successful_watermark=previous, last_success_at=previous,
        )
        return get_or_create(**kwargs)

    create = Mock(side_effect=competing_creation)
    monkeypatch.setattr(MeetingNoteSyncState.objects, "get_or_create", create)
    result = granola_sync.sync_granola_meeting_notes(client=None)
    create.assert_called_once_with(source=MeetingNote.Source.GRANOLA)
    assert MeetingNoteSyncState.objects.count() == 1
    assert result.watermark_before == previous
    assert result.database_read_retries == 0
