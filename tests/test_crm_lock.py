from unittest.mock import MagicMock, Mock, call, patch

import pytest
from django.db import OperationalError, connections
from psycopg.errors import ConnectionTimeout, InvalidPassword

from linkedin.crm_lock import CrmRefreshAlreadyRunning, crm_refresh_lock


def test_postgres_crm_lock_rejects_concurrent_refresh():
    connection = MagicMock()
    connection.vendor = "postgresql"
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = (False,)

    with (
        patch.object(connections["default"], "copy", return_value=connection),
        patch("time.sleep") as sleep,
        pytest.raises(CrmRefreshAlreadyRunning, match="already running"),
    ):
        with crm_refresh_lock():
            pass

    connection.close.assert_called_once()
    sleep.assert_not_called()


def test_postgres_crm_lock_releases_after_failure():
    connection = MagicMock()
    connection.vendor = "postgresql"
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = (True,)

    with (
        patch.object(connections["default"], "copy", return_value=connection),
        pytest.raises(RuntimeError, match="boom"),
    ):
        with crm_refresh_lock():
            raise RuntimeError("boom")

    statements = [call.args[0] for call in cursor.execute.call_args_list]
    assert statements == [
        "SELECT pg_try_advisory_lock(%s)",
        "SELECT pg_advisory_unlock(%s)",
    ]
    connection.close.assert_called_once()


def test_local_crm_lock_rejects_reentry():
    connection = MagicMock(vendor="sqlite")
    with patch.object(connections["default"], "copy", return_value=connection):
        with crm_refresh_lock():
            with pytest.raises(CrmRefreshAlreadyRunning, match="already running"):
                with crm_refresh_lock():
                    pass
    connection.ensure_connection.assert_not_called()


def _database_error(cause):
    error = OperationalError("private driver detail")
    error.__cause__ = cause
    return error


def _postgres_connection(*connect_outcomes):
    """Model Django's lazy cursor connection without opening a database."""
    connection = MagicMock(
        vendor="postgresql", connection=None, settings_dict={"OPTIONS": {}},
    )
    connect = Mock(side_effect=connect_outcomes or [None])
    cursor_context = MagicMock()
    cursor = cursor_context.__enter__.return_value
    cursor.fetchone.return_value = (True,)

    def ensure_connection():
        if connection.connection is None:
            connect()
            connection.connection = object()

    def open_cursor():
        connection.ensure_connection()
        return cursor_context

    def close():
        connection.connection = None

    connection.ensure_connection.side_effect = ensure_connection
    connection.cursor.side_effect = open_cursor
    connection.close.side_effect = close
    return connection, cursor, connect


@pytest.mark.parametrize("timeouts", [1, 2])
def test_connection_timeouts_retry_before_lock_only(timeouts, caplog):
    errors = [_database_error(ConnectionTimeout()) for _ in range(timeouts)]
    connection, cursor, connect = _postgres_connection(*errors, None)
    body = Mock()
    with (
        patch.object(connections["default"], "copy", return_value=connection),
        patch("time.sleep") as sleep,
    ):
        with crm_refresh_lock():
            body()

    assert connect.call_count == timeouts + 1
    assert connection.close.call_count == timeouts + 1
    assert sleep.call_args_list == [call(5), call(15)][:timeouts]
    body.assert_called_once_with()
    assert [c.args[0] for c in cursor.execute.call_args_list] == [
        "SELECT pg_try_advisory_lock(%s)", "SELECT pg_advisory_unlock(%s)",
    ]
    assert len(caplog.records) == timeouts
    assert "private driver detail" not in caplog.text


def test_connection_timeout_exhaustion_never_enters_lock_or_body():
    errors = [_database_error(ConnectionTimeout()) for _ in range(3)]
    connection, cursor, connect = _postgres_connection(*errors)
    body = Mock()
    with (
        patch.object(connections["default"], "copy", return_value=connection),
        patch("time.sleep") as sleep,
        pytest.raises(OperationalError) as caught,
    ):
        with crm_refresh_lock():
            body()

    assert caught.value is errors[-1]
    assert connect.call_count == connection.close.call_count == 3
    assert sleep.call_args_list == [call(5), call(15)]
    cursor.execute.assert_not_called()
    body.assert_not_called()


def test_real_django_wrapper_preserves_retryable_driver_cause(django_db_blocker):
    from django.db.backends.postgresql.base import DatabaseWrapper

    connection = DatabaseWrapper(dict(connections["default"].settings_dict))
    with (
        patch.object(connection, "get_new_connection", side_effect=ConnectionTimeout()) as connect,
        patch.object(connections["default"], "copy", return_value=connection),
        patch("time.sleep") as sleep,
        django_db_blocker.unblock(),
        pytest.raises(OperationalError) as caught,
    ):
        with crm_refresh_lock():
            pytest.fail("Exhausted connection must not enter publisher body")

    assert isinstance(caught.value.__cause__, ConnectionTimeout)
    assert connect.call_count == 3
    assert sleep.call_args_list == [call(5), call(15)]


def test_timeout_recovery_does_not_retry_a_competing_owner():
    connection, cursor, connect = _postgres_connection(
        _database_error(ConnectionTimeout()), None,
    )
    cursor.fetchone.return_value = (False,)
    with (
        patch.object(connections["default"], "copy", return_value=connection),
        patch("time.sleep") as sleep,
        pytest.raises(CrmRefreshAlreadyRunning),
    ):
        with crm_refresh_lock():
            pytest.fail("Competing owner must not enter publisher body")

    assert connect.call_count == 2
    sleep.assert_called_once_with(5)
    cursor.execute.assert_called_once()
    assert cursor.execute.call_args.args[0] == "SELECT pg_try_advisory_lock(%s)"


@pytest.mark.parametrize("cause", [InvalidPassword(), None])
def test_other_connection_failures_are_not_retried(cause):
    error = _database_error(cause)
    connection, cursor, connect = _postgres_connection(error)
    with (
        patch.object(connections["default"], "copy", return_value=connection),
        patch("time.sleep") as sleep,
        pytest.raises(OperationalError) as caught,
    ):
        with crm_refresh_lock():
            pytest.fail("Failed connection must not enter publisher body")

    assert caught.value is error
    connect.assert_called_once_with()
    connection.close.assert_called_once_with()
    sleep.assert_not_called()
    cursor.execute.assert_not_called()


@pytest.mark.parametrize("stage", ["acquire", "acquire_result", "body", "release"])
def test_timeout_after_connect_never_retries_lock_or_body(stage):
    error = _database_error(ConnectionTimeout())
    connection, cursor, connect = _postgres_connection(None)
    if stage == "acquire":
        cursor.execute.side_effect = error
    elif stage == "acquire_result":
        cursor.fetchone.side_effect = error
    elif stage == "release":
        cursor.execute.side_effect = [None, error]
    body = Mock(side_effect=error if stage == "body" else None)
    with (
        patch.object(connections["default"], "copy", return_value=connection),
        patch("time.sleep") as sleep,
        pytest.raises(OperationalError) as caught,
    ):
        with crm_refresh_lock():
            body()

    assert caught.value is error
    connect.assert_called_once_with()
    connection.close.assert_called_once_with()
    sleep.assert_not_called()
    assert body.call_count == (0 if stage.startswith("acquire") else 1)
    assert cursor.execute.call_count == (1 if stage.startswith("acquire") else 2)


@pytest.mark.parametrize("configured,expected", [(None, 10), (0, 10), (60, 10), (3, 3), ("5", 5)])
def test_lock_connect_timeout_is_bounded_without_mutating_parent_options(configured, expected):
    connection, _, _ = _postgres_connection(None)
    options = {"options": "-c statement_timeout=30000"}
    if configured is not None:
        options["connect_timeout"] = configured
    connection.settings_dict["OPTIONS"] = options
    before = dict(options)
    with patch.object(connections["default"], "copy", return_value=connection):
        with crm_refresh_lock():
            assert connection.settings_dict["OPTIONS"]["connect_timeout"] == expected
            assert connection.settings_dict["OPTIONS"]["options"] == before["options"]

    assert options == before
