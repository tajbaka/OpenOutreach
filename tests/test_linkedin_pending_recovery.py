from copy import deepcopy
from unittest.mock import MagicMock, Mock

import pytest
from django.db import InterfaceError, OperationalError
from django.db.backends.postgresql.base import DatabaseWrapper
from django.db.models.query import QuerySet
from psycopg import OperationalError as DriverOperationalError
from psycopg.errors import ConnectionTimeout, InvalidPassword, QueryCanceled

from crm.models import Message
from linkedin import linkedin_pending as pending
from linkedin.notifications import linkedin_pending_sheet as publisher
from tests.factories import LeadFactory
from tests.test_linkedin_pending import NOW, message
from tests.test_linkedin_pending_sheet import NativeSheet


@pytest.fixture
def database_reads(monkeypatch):
    """Real Django connection-error wrapping with fake PostgreSQL transports.

    Successful querysets still read the isolated test DB. No PostgreSQL server
    or provider is contacted, including when simulating a reconnect timeout.
    """
    database = DatabaseWrapper({"AUTOCOMMIT": True, "OPTIONS": {}}, alias="pending-read")
    database.autocommit = True
    transports, dead, queries = [], set(), []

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
    monkeypatch.setattr(pending, "connection", database, raising=False)
    sleep = Mock()
    monkeypatch.setattr("time.sleep", sleep)
    fetch_all = QuerySet._fetch_all

    def fetch(query):
        if query.model is Message and query._result_cache is None:
            queries.append(query)
            database.ensure_connection()
        return fetch_all(query)

    monkeypatch.setattr(QuerySet, "_fetch_all", fetch)
    return database, transports, dead, queries, connector, sleep


@pytest.fixture
def source_rows():
    for index, state in enumerate(("pending", "replied", "ambiguous")):
        lead = LeadFactory(first_name="Test", last_name=state, company_name="Example")
        message(
            lead, direction=Message.Direction.INBOUND, body="Can you send pricing?",
            offset_days=-2, operator="Arian", thread=f"thread-{index}",
        )
        if state != "pending":
            message(
                lead, direction=Message.Direction.OUTBOUND, body="Requested information",
                offset_days=-1, operator="Chuka" if state == "ambiguous" else "Arian",
                thread=f"thread-{index}",
            )


def fail_connections(connector, failures):
    connect = connector.side_effect

    def failing_connect():
        if connector.call_count <= failures:
            raise ConnectionTimeout("private timeout details")
        connect()

    connector.side_effect = failing_connect


@pytest.mark.parametrize("failures", [1, 2])
def test_startup_timeout_recovers_with_complete_source_and_fresh_queries(
    database_reads, source_rows, caplog, failures,
):
    database, _, _, queries, connector, sleep = database_reads
    fail_connections(connector, failures)

    rows, counts = pending.build_linkedin_pending(now=NOW)

    assert [row.name for row in rows] == ["Test pending"]
    assert counts["recent_inbound"] == 3
    assert counts["ambiguous_threads"] == counts["replied_threads"] == 1
    assert counts["database_read_retries"] == failures
    assert connector.call_count == failures + 1
    assert len(queries) == len({id(query) for query in queries}) == failures + 1
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)][:failures]
    assert database.is_usable()
    assert "private" not in caplog.text


@pytest.mark.parametrize("reconnect_timeout", [False, True])
def test_partial_conversation_failure_discards_results_and_counts_before_publish(
    monkeypatch, database_reads, source_rows, caplog, reconnect_timeout,
):
    database, transports, dead, queries, connector, sleep = database_reads
    original = QuerySet.iterator
    attempts = []
    connect = connector.side_effect

    def reconnect():
        if reconnect_timeout and connector.call_count == 2:
            raise ConnectionTimeout("private reconnect details")
        connect()

    connector.side_effect = reconnect

    def interrupted(query, *args, **kwargs):
        if query.model is not Message:
            yield from original(query, *args, **kwargs)
            return
        attempts.append(query)
        rows = original(query, *args, **kwargs)
        if len(attempts) == 1:
            # Lose the socket after the inbound rows but before later replies
            # and the conflicting owner. None of this partial view may publish.
            yield next(rows)
            dead.add(database.connection)
            with database.cursor() as cursor:
                cursor.execute("SELECT synthetic_thread")
        yield from rows

    monkeypatch.setattr(QuerySet, "iterator", interrupted)
    from linkedin import conf
    from linkedin.notifications import sheets

    book = NativeSheet()
    monkeypatch.setattr(sheets, "_gspread_client", lambda: book)
    monkeypatch.setattr(conf, "GOOGLE_SHEETS_ID", book.id)

    result = publisher.sync_linkedin_pending(dry_run=False, now=NOW)

    assert result["verified"] is True
    assert result["rows"] == 1
    assert result["recent_inbound"] == 3
    assert result["ambiguous_threads"] == result["replied_threads"] == 1
    assert result["database_read_retries"] == 1 + int(reconnect_timeout)
    assert len(attempts) == 2
    assert len(queries) == connector.call_count == 2 + int(reconnect_timeout)
    assert attempts[0] is not attempts[1] and queries[0] is not queries[1]
    transports[0].close.assert_called_once()
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)][:1 + int(reconnect_timeout)]
    assert "private" not in caplog.text


def test_exhausted_timeout_leaves_sheet_untouched(monkeypatch, database_reads, caplog):
    _, _, _, queries, connector, sleep = database_reads
    fail_connections(connector, 3)
    from linkedin import conf
    from linkedin.notifications import sheets

    book = NativeSheet()
    before = deepcopy(book.sheets)
    monkeypatch.setattr(sheets, "_gspread_client", lambda: book)
    monkeypatch.setattr(conf, "GOOGLE_SHEETS_ID", book.id)

    with pytest.raises(OperationalError, match="after 3 attempts") as caught:
        publisher.sync_linkedin_pending(dry_run=False, now=NOW)

    assert book.sheets == before and book.batches == []
    assert len(queries) == connector.call_count == 3
    assert [call.args for call in sleep.call_args_list] == [(5,), (15,)]
    assert "private" not in str(caught.value) + caplog.text


@pytest.mark.parametrize("atomic,autocommit", [(True, False), (False, False)])
def test_never_reconnects_inside_caller_transaction(monkeypatch, database_reads, atomic, autocommit):
    database, transports, dead, _, connector, sleep = database_reads
    database.ensure_connection()
    database.in_atomic_block, database.autocommit = atomic, autocommit
    dead.add(database.connection)
    error = InterfaceError("private transaction details")
    monkeypatch.setattr(QuerySet, "_fetch_all", Mock(side_effect=error))

    with pytest.raises(InterfaceError) as caught:
        pending.build_linkedin_pending(now=NOW)

    assert caught.value is error
    assert connector.call_count == 1
    transports[0].close.assert_not_called()
    sleep.assert_not_called()


@pytest.mark.parametrize("failure", ["authentication", "query", "untyped_timeout"])
def test_nonrecoverable_errors_propagate_without_retry(monkeypatch, database_reads, failure):
    database, _, _, _, connector, sleep = database_reads
    if failure == "query":
        database.ensure_connection()
    error = OperationalError("connection timeout expired")
    if failure != "untyped_timeout":
        error.__cause__ = InvalidPassword("private") if failure == "authentication" else QueryCanceled("private")
    monkeypatch.setattr(QuerySet, "_fetch_all", Mock(side_effect=error))
    close = Mock()
    monkeypatch.setattr(database, "close", close)

    with pytest.raises(OperationalError) as caught:
        pending.build_linkedin_pending(now=NOW)

    assert caught.value is error
    assert connector.call_count == int(failure == "query")
    close.assert_not_called()
    sleep.assert_not_called()


def test_sheet_write_failure_is_never_retried(monkeypatch, database_reads, source_rows):
    _, _, _, queries, _, sleep = database_reads
    from linkedin import conf
    from linkedin.notifications import sheets

    book = NativeSheet()
    monkeypatch.setattr(sheets, "_gspread_client", lambda: book)
    monkeypatch.setattr(conf, "GOOGLE_SHEETS_ID", book.id)
    error = OperationalError("private write details")
    error.__cause__ = ConnectionTimeout("private")
    write = Mock(side_effect=error)
    monkeypatch.setattr(book, "batch_update", write)

    with pytest.raises(OperationalError) as caught:
        publisher.sync_linkedin_pending(dry_run=False, now=NOW)

    assert caught.value is error
    assert len(queries) == 1
    write.assert_called_once()
    sleep.assert_not_called()
