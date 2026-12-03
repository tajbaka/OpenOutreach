from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, connections, transaction
from django.db.backends.postgresql.base import DatabaseWrapper
from psycopg import OperationalError as DriverOperationalError
from psycopg.errors import ConnectionTimeout, InvalidPassword, QueryCanceled

from gmail.data_sync import GmailContextSyncResult
from linkedin.management.commands import sync_crm_v2_context, sync_gmail_context


@pytest.fixture
def receipts(monkeypatch):
    """Exercise real Django atomic/error handling with synthetic PG transports."""
    database = DatabaseWrapper({"AUTOCOMMIT": True, "OPTIONS": {}}, alias="receipt-test")
    transports, committed = [], []
    faults = {"inserts": set(), "commit": False, "rollback": False, "connect": None}

    def connect():
        if faults["connect"]:
            error, faults["connect"] = faults["connect"], None
            raise error
        transport = MagicMock(closed=False)
        transport.pending = []

        def execute(*_args, **_kwargs):
            if transport.closed:
                raise DriverOperationalError("private connection details")

        def commit():
            execute()
            committed.extend(transport.pending)
            transport.pending.clear()
            if faults["commit"]:
                transport.closed = True
                raise DriverOperationalError("private lost commit acknowledgement")

        def rollback():
            transport.pending.clear()
            if transport.closed and faults["rollback"]:
                raise DriverOperationalError("private rollback failure")

        def close():
            transport.closed = True
            transport.pending.clear()

        transport.cursor.return_value.execute.side_effect = execute
        transport.cursor.return_value.__enter__.return_value = transport.cursor.return_value
        transport.commit.side_effect = commit
        transport.rollback.side_effect = rollback
        transport.close.side_effect = close
        database.connection = transport
        database.autocommit = True
        database.closed_in_transaction = database.needs_rollback = False
        transports.append(transport)

    connector = Mock(side_effect=connect)
    monkeypatch.setattr(database, "connect", connector)
    monkeypatch.setattr(database, "create_cursor", lambda _name=None: database.connection.cursor())
    monkeypatch.setattr(sync_gmail_context, "connection", database)
    monkeypatch.setattr(sync_crm_v2_context, "connection", database)
    monkeypatch.setattr(connections._connections, database.alias, database, raising=False)
    monkeypatch.setattr(sync_gmail_context, "transaction", SimpleNamespace(
        atomic=lambda: transaction.atomic(using=database.alias),
    ))
    sleep = Mock()
    monkeypatch.setattr("time.sleep", sleep)
    database.ensure_connection()

    def create(**fields):
        with database.cursor() as cursor:
            cursor.execute("INSERT synthetic_receipt")
            database.connection.pending.append(fields)
            if writer.call_count in faults["inserts"]:
                database.connection.closed = True
                # The INSERT may have executed, but COMMIT has not been sent.
                cursor.execute("receive synthetic_insert_result")

    writer = Mock(side_effect=create)
    monkeypatch.setattr(sync_gmail_context.WorkflowRun, "objects", SimpleNamespace(create=writer))
    monkeypatch.setattr(sync_gmail_context, "GMAIL_OPERATOR_MAPPING", {
        "operator_one": {"gmail_account": "mailbox"},
        "operator_two": {"gmail_account": "mailbox"},
    })
    return SimpleNamespace(
        database=database, transports=transports, committed=committed,
        faults=faults, connector=connector, sleep=sleep, writer=writer,
    )


@pytest.fixture
def pipeline(monkeypatch):
    monkeypatch.setattr(sync_gmail_context.Command, "_resolve_account_operators",
                        lambda *_args: [("mailbox", "operator_one")])
    monkeypatch.setattr(sync_gmail_context.Command, "_operator_by_self_email", lambda *_args: {})
    monkeypatch.setattr(sync_gmail_context, "GmailClient", Mock())
    monkeypatch.setattr(sync_gmail_context, "self_emails_for_client", lambda _client: {"self"})
    monkeypatch.setattr(sync_gmail_context.Command, "_lead_queryset", lambda *_args: [])
    monkeypatch.setattr(sync_gmail_context.Command, "_gmail_sync_state", lambda *_args: {})
    threads = Mock(return_value=GmailContextSyncResult(gmail_threads_deferred=2))
    checkpoint = Mock()
    monkeypatch.setattr(sync_gmail_context, "sync_gmail_threads", threads)
    monkeypatch.setattr(sync_gmail_context.Command, "_write_gmail_sync_state", checkpoint)
    monkeypatch.setattr(sync_crm_v2_context, "_private_discovery_candidates", lambda: [])
    email_first = Mock(return_value=Mock(
        input_candidates=0, created_lead_ids=[], counts=lambda: {}, issue_counts=lambda: {},
    ))
    granola = Mock(return_value={"status": "success", "source_available": True})
    monkeypatch.setattr(sync_crm_v2_context, "apply_email_first_leads", email_first)
    monkeypatch.setattr(sync_crm_v2_context, "dry_run_email_first_leads", email_first)
    monkeypatch.setattr(sync_crm_v2_context, "_sync_granola", granola)
    return threads, checkpoint, email_first, granola


@pytest.mark.parametrize("failed_insert", [1, 2])
@pytest.mark.parametrize("rollback_failure", [False, True])
def test_receipts_recover_without_replaying_ingestion_or_partial_receipts(
    receipts, pipeline, capsys, failed_insert, rollback_failure,
):
    receipts.faults.update(inserts={failed_insert}, rollback=rollback_failure)
    call_command("sync_crm_v2_context", apply=True)

    output = capsys.readouterr()
    report = json.loads(output.out)
    assert report["gmail"]["status"] == "refreshed"
    assert report["gmail"]["warning_lines_suppressed"] == 1
    assert report["granola"]["source_available"] is True
    assert [row["operator"] for row in receipts.committed] == ["operator_one", "operator_two"]
    assert all(row["counts"]["gmail_threads_deferred"] == 2 for row in receipts.committed)
    assert receipts.writer.call_count == failed_insert + 2
    assert receipts.transports[0].commit.call_count == 0
    assert [call.args for call in receipts.sleep.call_args_list] == [(5,)]
    assert all(phase.call_count == 1 for phase in pipeline)
    assert "private" not in output.out + output.err


def test_receipt_exhaustion_keeps_run_incomplete(receipts, pipeline, capsys):
    receipts.faults["inserts"] = {1, 2, 3}
    with pytest.raises(CommandError, match="after 3 attempts") as caught:
        call_command("sync_crm_v2_context", apply=True)
    assert receipts.committed == []
    assert receipts.writer.call_count == 3
    assert [phase.call_count for phase in pipeline] == [1, 1, 0, 0]
    assert [call.args for call in receipts.sleep.call_args_list] == [(5,), (15,)]
    assert capsys.readouterr().out == ""
    assert "private" not in str(caught.value)


def test_later_mailbox_failure_preserves_completed_mailbox(receipts, pipeline, monkeypatch):
    sync_gmail_context.GMAIL_OPERATOR_MAPPING["operator_three"] = {"gmail_account": "next"}
    monkeypatch.setattr(sync_gmail_context.Command, "_resolve_account_operators",
                        lambda *_args: [("mailbox", "operator_one"), ("next", "operator_three")])
    receipts.faults["inserts"] = {3}
    call_command("sync_crm_v2_context", apply=True, stdout=io.StringIO())
    assert [row["operator"] for row in receipts.committed] == [
        "operator_one", "operator_two", "operator_three",
    ]
    assert receipts.writer.call_count == 4
    assert [phase.call_count for phase in pipeline] == [2, 2, 1, 1]


def test_uncertain_commit_never_retries_or_claims_completion(receipts, pipeline, capsys):
    receipts.faults["commit"] = True
    with pytest.raises(OperationalError):
        call_command("sync_crm_v2_context", apply=True)
    assert len(receipts.committed) == receipts.writer.call_count == 2
    assert [phase.call_count for phase in pipeline] == [1, 1, 0, 0]
    receipts.sleep.assert_not_called()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("atomic", [False, True])
def test_receipt_failure_does_not_reconnect_inside_caller_transaction(receipts, atomic):
    receipts.database.autocommit = False
    receipts.database.in_atomic_block = atomic
    receipts.faults["inserts"] = {1}
    with pytest.raises(OperationalError):
        sync_gmail_context.Command()._record_workflow_runs("mailbox", GmailContextSyncResult())
    assert receipts.connector.call_count == 1
    receipts.transports[0].close.assert_not_called()
    receipts.sleep.assert_not_called()


@pytest.mark.parametrize("error_type", [QueryCanceled, InvalidPassword, ValueError])
def test_receipt_query_auth_and_unexpected_errors_propagate(receipts, error_type):
    if error_type is InvalidPassword:
        receipts.database.close()
        receipts.faults["connect"] = error_type("private failure")
    else:
        def fail(**_fields):
            with receipts.database.wrap_database_errors:
                raise error_type("private failure")
        receipts.writer.side_effect = fail
    with pytest.raises(ValueError if error_type is ValueError else OperationalError):
        sync_gmail_context.Command()._record_workflow_runs("mailbox", GmailContextSyncResult())
    receipts.sleep.assert_not_called()
    assert receipts.committed == []


def test_receipt_connect_timeout_uses_same_bounded_budget(receipts):
    receipts.database.close()
    receipts.faults["connect"] = ConnectionTimeout("private timeout")
    receipts.faults["inserts"] = {1}
    sync_gmail_context.Command(stderr=io.StringIO())._record_workflow_runs(
        "mailbox", GmailContextSyncResult(),
    )
    assert len(receipts.committed) == 2
    assert [call.args for call in receipts.sleep.call_args_list] == [(5,), (15,)]


def test_auth_failure_during_rollback_reconnect_is_not_retried(receipts):
    receipts.faults.update(inserts={1}, rollback=True)
    receipts.faults["connect"] = InvalidPassword("private authentication failure")
    with pytest.raises(OperationalError) as caught:
        sync_gmail_context.Command()._record_workflow_runs("mailbox", GmailContextSyncResult())
    assert isinstance(caught.value.__cause__, InvalidPassword)
    receipts.sleep.assert_not_called()
    assert receipts.writer.call_count == 1
    assert receipts.committed == []


def test_dry_run_does_not_write_receipts(receipts, pipeline, capsys):
    call_command("sync_crm_v2_context")
    assert json.loads(capsys.readouterr().out)["gmail"]["status"] == "checked_no_write"
    receipts.writer.assert_not_called()
    receipts.sleep.assert_not_called()
    pipeline[1].assert_not_called()
