from __future__ import annotations

from datetime import datetime, timezone
from io import StringIO
from unittest.mock import MagicMock, Mock

import pytest
from django.core.management import call_command
from django.db import OperationalError
from django.db.backends.postgresql.base import DatabaseWrapper
from django.db.models.query import QuerySet
from psycopg import OperationalError as DriverOperationalError
from psycopg.errors import ConnectionTimeout, InvalidPassword, QueryCanceled

from crm.models import Lead, Message
from gmail import data_sync
from linkedin.management.commands import sync_gmail_context
from linkedin.models import WorkflowRun
from tests.test_gmail_data_sync import _Client, _thread_message


@pytest.fixture
def message_database(monkeypatch):
    """Exercise Django's real error wrapping/probe without a database server."""
    database = DatabaseWrapper({"AUTOCOMMIT": True, "OPTIONS": {}}, alias="message-read")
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
    monkeypatch.setattr(data_sync, "connection", database, raising=False)
    sleep = Mock()
    monkeypatch.setattr("time.sleep", sleep)
    database.ensure_connection()
    return database, transports, dead, connector, sleep


@pytest.fixture
def mailbox(monkeypatch):
    lead = Lead.objects.create(email="contact@example.invalid")
    other = Lead.objects.create(email="other@example.invalid")
    messages = [
        _thread_message(
            id=f"m{i}", thread_id=f"t{i}", sender=lead.email,
            to="self@example.invalid", when=datetime.now(timezone.utc),
        )
        for i in (1, 2)
    ]
    client = _Client(messages, [
        {"id": msg["threadId"], "messages": [msg]} for msg in messages
    ])
    persist = Mock(return_value=1)
    monkeypatch.setattr(data_sync, "persist_gmail_threads", persist)

    def run():
        return data_sync.sync_gmail_threads(
            client=client, leads=[lead, other], self_emails={"self@example.invalid"},
            since_days=365, dry_run=False, discover_unmapped=False,
        )

    return lead, client, persist, run


def _fail_read(monkeypatch, database_fixture, *, first_read, failures):
    database, _transports, dead, _connector, _sleep = database_fixture
    original = QuerySet.values_list
    attempts = []

    def values(query, *fields, **kwargs):
        if query.model is not Message:
            return original(query, *fields, **kwargs)
        attempts.append(query)
        fail = first_read <= len(attempts) < first_read + failures

        def rows():
            database.ensure_connection()
            assert database.is_usable()  # The socket dies after a successful probe.
            if fail:
                # An incomplete dedup/owner read must never leak into matching.
                partial = data_sync._scoped_gmail_id(
                    "eddy_boundera", "m1" if first_read == 1 else "m2",
                )
                other_id = Lead.objects.get(email="other@example.invalid").id
                yield partial if kwargs.get("flat") else (partial, other_id)
                dead.add(database.connection)
            with database.cursor() as cursor:
                cursor.execute("SELECT synthetic_message_identity")
            yield from original(query, *fields, **kwargs)

        return rows()

    monkeypatch.setattr(QuerySet, "values_list", values)
    return attempts


@pytest.mark.parametrize("first_read", [1, 3])
@pytest.mark.parametrize("failures", [1, 2])
def test_message_reads_recover_without_replaying_searches_fetches_or_writes(
    monkeypatch, message_database, mailbox, caplog, first_read, failures,
):
    database, transports, _dead, connector, sleep = message_database
    lead, client, persist, run = mailbox
    attempts = _fail_read(
        monkeypatch, message_database, first_read=first_read, failures=failures,
    )

    result = run()

    assert len(attempts) == 3 + failures
    assert len({id(query) for query in attempts}) == len(attempts)
    assert connector.call_count == failures + 1
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)][:failures]
    assert all(transport.close.call_count == 1 for transport in transports[:-1])
    assert database.is_usable()
    assert len(client._service.users().messages().list_calls) == 1
    assert len(client._service.users().threads().get_calls) == 2
    assert persist.call_count == result.gmail_messages_created == 2
    assert all(call.kwargs["lead"] == lead for call in persist.call_args_list)
    assert result.gmail_threads_fetched == result.gmail_threads_matched == 2
    assert len(result.gmail_processed_thread_versions) == 2
    assert result.gmail_database_read_retries == failures
    assert data_sync.combine_results(result).gmail_database_read_retries == failures
    assert "private" not in caplog.text


def test_exhausted_read_fails_without_finishing_or_replaying_prior_writes(
    monkeypatch, message_database, mailbox, caplog,
):
    _database, _transports, _dead, connector, sleep = message_database
    _lead, client, persist, run = mailbox
    attempts = _fail_read(monkeypatch, message_database, first_read=3, failures=3)

    with pytest.raises(OperationalError, match="after 3 attempts") as caught:
        run()

    assert len(attempts) == 5
    assert connector.call_count == 3
    assert sleep.call_count == 2
    assert persist.call_count == 1
    assert len(client._service.users().threads().get_calls) == 2
    assert "private" not in str(caught.value) + caplog.text


@pytest.mark.parametrize("atomic,autocommit", [(True, False), (False, False)])
def test_read_recovery_never_discards_a_caller_transaction(
    monkeypatch, message_database, mailbox, atomic, autocommit,
):
    database, transports, _dead, connector, sleep = message_database
    database.in_atomic_block, database.autocommit = atomic, autocommit
    _fail_read(monkeypatch, message_database, first_read=1, failures=1)

    with pytest.raises(OperationalError):
        mailbox[-1]()

    transports[0].close.assert_not_called()
    sleep.assert_not_called()
    assert connector.call_count == 1
    mailbox[2].assert_not_called()


@pytest.mark.parametrize("failure", ["query", "authentication", "write"])
def test_unrelated_errors_and_ingestion_writes_are_not_retried(
    monkeypatch, message_database, mailbox, failure,
):
    database, transports, dead, _connector, sleep = message_database
    error = OperationalError("private details")
    if failure == "write":
        dead.add(database.connection)
        mailbox[2].side_effect = error
    else:
        error.__cause__ = (
            QueryCanceled("private query") if failure == "query"
            else InvalidPassword("private authentication")
        )
        if failure == "authentication":
            database.connection = None
        monkeypatch.setattr(QuerySet, "values_list", Mock(side_effect=error))

    with pytest.raises(OperationalError) as caught:
        mailbox[-1]()

    assert caught.value is error
    transports[0].close.assert_not_called()
    sleep.assert_not_called()
    assert mailbox[2].call_count == int(failure == "write")


def test_reconnect_timeout_uses_same_read_attempt_budget(
    monkeypatch, message_database, mailbox,
):
    database, _transports, _dead, connector, sleep = message_database
    _fail_read(monkeypatch, message_database, first_read=1, failures=1)
    reconnect = connector.side_effect
    # Complete the second reconnect using the same fake transport lifecycle.
    calls = 0

    def connect():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionTimeout("private timeout")
        reconnect()

    connector.side_effect = connect
    result = mailbox[-1]()
    assert database.is_usable()
    assert result.gmail_database_read_retries == 2
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)]
    assert mailbox[2].call_count == 2


@pytest.mark.parametrize("failures", [1, 3])
def test_command_records_recovery_only_after_complete_reads(
    monkeypatch, message_database, mailbox, failures,
):
    lead, client, _persist, _run = mailbox
    _fail_read(monkeypatch, message_database, first_read=1, failures=failures)
    monkeypatch.setattr(sync_gmail_context, "GmailClient", lambda **_kwargs: client)
    monkeypatch.setattr(
        sync_gmail_context, "self_emails_for_client", lambda _client: {"self@example.invalid"},
    )
    monkeypatch.setattr(sync_gmail_context.Command, "_load_leads", lambda *_args: [lead])
    monkeypatch.setattr(sync_gmail_context.Command, "_gmail_sync_state", lambda *_args: {})
    state = Mock()
    monkeypatch.setattr(sync_gmail_context.Command, "_write_gmail_sync_state", state)
    stdout = StringIO()
    if failures == 3:
        with pytest.raises(OperationalError, match="Ingestion is incomplete"):
            call_command("sync_gmail_context", account=client.account_key, skip_notes=True, stdout=stdout)
        state.assert_not_called()
        assert not WorkflowRun.objects.filter(name="data-sync").exists()
        assert "Done." not in stdout.getvalue()
    else:
        call_command("sync_gmail_context", account=client.account_key, skip_notes=True, stdout=stdout)
        state.assert_called_once()
        assert "database_read_retries=1" in stdout.getvalue()
        counts = list(WorkflowRun.objects.filter(name="data-sync").values_list("counts", flat=True))
        assert counts
        assert all(count["gmail_database_read_retries"] == 1 for count in counts)
