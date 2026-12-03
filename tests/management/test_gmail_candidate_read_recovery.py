from __future__ import annotations

import io
import json
from unittest.mock import MagicMock, Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.db.backends.postgresql.base import DatabaseWrapper
from psycopg import OperationalError as DriverOperationalError
from psycopg.errors import ConnectionTimeout, InvalidPassword, QueryCanceled

from gmail.data_sync import GmailContextSyncResult
from linkedin.management.commands import sync_crm_v2_context, sync_gmail_context


@pytest.fixture
def candidate_database(monkeypatch):
    """Real Django error wrapping and health probes, without a database server."""
    database = DatabaseWrapper({"AUTOCOMMIT": True, "OPTIONS": {}}, alias="read-test")
    database.autocommit = True
    transports, dead = [], set()

    def connect():
        transport = MagicMock()

        def execute(*_args, **_kwargs):
            if transport in dead:
                raise DriverOperationalError("private connection details")

        transport.cursor.return_value.execute.side_effect = execute
        transport.cursor.return_value.__enter__.return_value = transport.cursor.return_value
        database.connection = transport
        transports.append(transport)

    connector = Mock(side_effect=connect)
    monkeypatch.setattr(database, "connect", connector)
    monkeypatch.setattr(database, "create_cursor", lambda _name=None: database.connection.cursor())
    monkeypatch.setattr(sync_gmail_context, "connection", database, raising=False)
    monkeypatch.setattr(sync_crm_v2_context, "connection", database)
    sleep = Mock()
    monkeypatch.setattr("time.sleep", sleep)
    database.ensure_connection()
    return database, transports, dead, connector, sleep


@pytest.fixture
def gmail_pipeline(monkeypatch):
    monkeypatch.setattr(sync_gmail_context, "GmailClient", Mock())
    monkeypatch.setattr(sync_gmail_context, "self_emails_for_client", lambda _client: {"self"})
    monkeypatch.setattr(sync_gmail_context.Command, "_gmail_sync_state", Mock(return_value={}))
    threads = Mock(side_effect=lambda **_kwargs: GmailContextSyncResult())
    state, receipt = Mock(), Mock()
    monkeypatch.setattr(sync_gmail_context, "sync_gmail_threads", threads)
    monkeypatch.setattr(sync_gmail_context.Command, "_write_gmail_sync_state", state)
    monkeypatch.setattr(sync_gmail_context.Command, "_record_workflow_runs", receipt)
    monkeypatch.setattr(sync_crm_v2_context, "_private_discovery_candidates", lambda: [])
    email_first = Mock(return_value=Mock(
        input_candidates=0, created_lead_ids=[], counts=lambda: {}, issue_counts=lambda: {},
    ))
    monkeypatch.setattr(sync_crm_v2_context, "apply_email_first_leads", email_first)
    monkeypatch.setattr(sync_crm_v2_context, "dry_run_email_first_leads", email_first)
    granola = Mock(return_value={"status": "success", "source_available": True})
    monkeypatch.setattr(sync_crm_v2_context, "_sync_granola", granola)
    return threads, state, receipt, email_first, granola


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("failed_account", [0, 1])
@pytest.mark.parametrize("failures", [1, 2])
def test_scheduled_gmail_read_recovers_after_startup_without_replaying_mailboxes(
    monkeypatch, candidate_database, gmail_pipeline, capsys, apply, failed_account, failures,
):
    database, transports, dead, connector, sleep = candidate_database
    threads, state, receipt, email_first, granola = gmail_pipeline
    reads = 0

    def query(_self, _options):
        nonlocal reads
        reads += 1
        database.ensure_connection()
        assert database.is_usable()  # A successful precheck cannot prevent this race.
        yield "partial result"  # Simulate a failure during queryset materialization.
        if failed_account < reads <= failed_account + failures:
            dead.add(database.connection)
        with database.cursor() as cursor:
            cursor.execute("SELECT synthetic_candidates")
        yield "complete result"

    monkeypatch.setattr(sync_gmail_context.Command, "_lead_queryset", query)
    call_command("sync_crm_v2_context", apply=apply)

    output = capsys.readouterr()
    report = json.loads(output.out)
    assert report["gmail"]["status"] == ("refreshed" if apply else "checked_no_write")
    assert report["gmail"]["warning_lines_suppressed"] == failures
    assert report["granola"]["source_available"] is True
    assert reads == 2 + failures
    assert connector.call_count == 1 + failures
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)][:failures]
    assert threads.call_count == 2
    for call in threads.call_args_list:
        assert call.kwargs["leads"] == ["partial result", "complete result"]
    assert state.call_count == receipt.call_count == (2 if apply else 0)
    email_first.assert_called_once()
    granola.assert_called_once()
    for transport in transports[:-1]:
        transport.close.assert_called_once()
    assert "private" not in output.out + output.err


def test_exhausted_read_does_not_publish_coverage_or_continue(
    monkeypatch, candidate_database, gmail_pipeline, capsys,
):
    database, _transports, dead, connector, sleep = candidate_database

    def query(_self, _options):
        database.ensure_connection()
        dead.add(database.connection)
        with database.cursor() as cursor:
            cursor.execute("SELECT synthetic_candidates")
        return []

    monkeypatch.setattr(sync_gmail_context.Command, "_lead_queryset", query)
    with pytest.raises(CommandError, match="after 3 attempts") as caught:
        call_command("sync_crm_v2_context", apply=True)

    assert connector.call_count == 3
    assert sleep.call_count == 2
    assert all(phase.call_count == 0 for phase in gmail_pipeline)
    output = capsys.readouterr()
    assert output.out == ""
    assert "private" not in str(caught.value) + output.err


@pytest.mark.parametrize("atomic,autocommit", [(True, False), (False, False)])
def test_read_failure_never_discards_an_open_transaction(
    monkeypatch, candidate_database, gmail_pipeline, atomic, autocommit,
):
    database, transports, dead, connector, sleep = candidate_database
    database.in_atomic_block, database.autocommit = atomic, autocommit
    dead.add(database.connection)

    def query(_self, _options):
        with database.cursor() as cursor:
            cursor.execute("SELECT synthetic_candidates")
        return []

    monkeypatch.setattr(sync_gmail_context.Command, "_lead_queryset", query)
    with pytest.raises(OperationalError):
        call_command("sync_gmail_context", skip_notes=True, stdout=io.StringIO())
    transports[0].close.assert_not_called()
    assert connector.call_count == 1
    sleep.assert_not_called()
    assert all(phase.call_count == 0 for phase in gmail_pipeline)


@pytest.mark.parametrize("failure", ["query", "authentication", "write"])
def test_unrelated_errors_and_writes_are_not_retried(
    monkeypatch, candidate_database, gmail_pipeline, failure,
):
    database, transports, dead, connector, sleep = candidate_database
    threads = gmail_pipeline[0]
    error = OperationalError("private error details")
    if failure == "query":
        error.__cause__ = QueryCanceled("private query details")
    elif failure == "authentication":
        error.__cause__ = InvalidPassword("private auth details")
        database.connection = None
    else:
        error.__cause__ = DriverOperationalError("private dropped connection details")
        dead.add(database.connection)
        threads.side_effect = error

    query = Mock(side_effect=error) if failure != "write" else Mock(return_value=[])
    monkeypatch.setattr(sync_gmail_context.Command, "_lead_queryset", query)
    with pytest.raises(OperationalError) as caught:
        call_command("sync_gmail_context", skip_notes=True, stdout=io.StringIO())
    assert caught.value is error
    query.assert_called_once()
    assert threads.call_count == int(failure == "write")
    assert all(phase.call_count == 0 for phase in gmail_pipeline[1:])
    transports[0].close.assert_not_called()
    assert connector.call_count == 1
    sleep.assert_not_called()


def test_reconnection_timeout_shares_the_read_attempt_budget(
    monkeypatch, candidate_database, gmail_pipeline, capsys,
):
    database, _transports, dead, connector, sleep = candidate_database
    reconnect = connector.side_effect
    attempts = 0
    reconnects = 0

    def reconnect_with_timeout():
        nonlocal reconnects
        reconnects += 1
        if reconnects == 1:
            raise ConnectionTimeout("private timeout")
        reconnect()

    def query(_self, _options):
        nonlocal attempts
        attempts += 1
        database.ensure_connection()
        if attempts == 1:
            dead.add(database.connection)
            connector.side_effect = reconnect_with_timeout
        with database.cursor() as cursor:
            cursor.execute("SELECT synthetic_candidates")
        return []

    monkeypatch.setattr(sync_gmail_context.Command, "_lead_queryset", query)
    call_command("sync_crm_v2_context", apply=True)
    assert json.loads(capsys.readouterr().out)["gmail"]["status"] == "refreshed"
    assert attempts == 4  # Three attempts for the first mailbox, one for the next.
    assert connector.call_count == 3
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)]
    assert gmail_pipeline[0].call_count == gmail_pipeline[1].call_count == 2
