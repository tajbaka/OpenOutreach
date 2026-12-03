from threading import Event
from unittest.mock import Mock

import psycopg
import pytest

from linkedin.database_health import probe_database, wait_for_database


def test_probe_uses_separate_read_only_bounded_sql_connection(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://fixture:private@invalid/db")
    cursor = Mock()
    cursor.fetchone.return_value = (1,)
    from unittest.mock import MagicMock
    connect = MagicMock()
    connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cursor
    monkeypatch.setattr("linkedin.database_health.psycopg.connect", connect)
    assert probe_database()["outcome"] == "success"
    cursor.execute.assert_called_once_with("SELECT 1")
    options = connect.call_args.kwargs
    assert options["connect_timeout"] == 5
    assert options["autocommit"] is True
    assert "default_transaction_read_only=on" in options["options"]
    assert "statement_timeout=5000" in options["options"]
    assert connect.return_value.__exit__.called


def test_timeout_is_categorical_and_does_not_leak_connection_details(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://fixture:private@invalid/db")
    monkeypatch.setattr("linkedin.database_health.psycopg.connect", Mock(side_effect=psycopg.errors.ConnectionTimeout("private password endpoint")))
    result = probe_database()
    assert result["outcome"] == "failed"
    assert result["reason"] == "connection_timeout"
    assert "private" not in str(result)


def test_unexpected_errors_are_not_hidden(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://fixture@invalid/db")
    monkeypatch.setattr("linkedin.database_health.psycopg.connect", Mock(side_effect=ValueError("bad configuration")))
    with pytest.raises(ValueError):
        probe_database()


def test_intermittent_database_never_releases_until_three_spaced_successes():
    outcomes = iter(["failed", "success", "failed", "success", "success", "success"])
    probe = Mock(side_effect=lambda: {"outcome": next(outcomes)})
    stopped = Mock()
    stopped.is_set.return_value = False
    stopped.wait.return_value = False
    waiting, recovered = Mock(), Mock()
    assert wait_for_database(probe=probe, stopped=stopped, on_wait=waiting, on_recovered=recovered)
    assert probe.call_count == 6
    assert stopped.wait.call_args_list == [((30,),)] * 5
    waiting.assert_called_once()
    recovered.assert_called_once()


def test_emergency_stop_interrupts_database_wait_without_recovery():
    stopped = Event()
    probe = Mock(side_effect=lambda: (stopped.set() or {"outcome": "failed"}))
    recovered = Mock()
    assert not wait_for_database(probe=probe, stopped=stopped, on_wait=Mock(), on_recovered=recovered)
    recovered.assert_not_called()


def test_cli_reports_any_failed_sample_and_never_exports_raw_errors(monkeypatch, capsys):
    import json
    import runpy
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    results = iter([
        {"outcome": "success", "reason": "sql_verified", "checked_at": "2026-12-03T23:00:00Z"},
        {"outcome": "failed", "reason": "connection_timeout", "checked_at": "2026-12-03T23:00:01Z"},
        {"outcome": "success", "reason": "sql_verified", "checked_at": "2026-12-03T23:00:02Z"},
    ])
    monkeypatch.setattr("linkedin.database_health.probe_database", lambda: next(results))
    runpy.run_path("scripts/check_database_health.py", run_name="__main__")
    result = json.loads(capsys.readouterr().out)
    assert result["outcome"] == "failed"
    assert result["successful_checks"] == 2
    monkeypatch.setattr("linkedin.database_health.probe_database", Mock(side_effect=ValueError("private DSN")))
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path("scripts/check_database_health.py", run_name="__main__")
    assert stopped.value.code == 1
    output = capsys.readouterr()
    assert "private" not in output.out + output.err


def test_routine_control_poll_only_waits_after_a_failed_probe(monkeypatch):
    import daemon_supervisor as supervisor
    probe = Mock(side_effect=[{"outcome": "success"}, {"outcome": "failed"}])
    wait = Mock(return_value=False)
    monkeypatch.setattr(supervisor, "probe_database", probe)
    monkeypatch.setattr(supervisor, "_wait_for_database_recovery", wait)
    assert supervisor._database_controls_ready(None)
    wait.assert_not_called()
    assert not supervisor._database_controls_ready(None)
    wait.assert_called_once_with(None)


def test_worker_launch_is_held_when_database_wait_is_interrupted(monkeypatch):
    import daemon_supervisor as supervisor
    from argparse import Namespace
    from types import SimpleNamespace
    stopped = Event()
    safety = SimpleNamespace(stopped=stopped, raise_if_failed=lambda: None)
    runtime, gmail = Mock(), Mock()
    runtime.poll.return_value = None
    gmail.poll.return_value = 1
    monkeypatch.setattr(supervisor.signal, "signal", Mock())
    monkeypatch.setattr(supervisor, "_maybe_pull_update", lambda args: False)
    monkeypatch.setattr(supervisor, "_gmail_account_for_supervisor", lambda: "eddy_boundera")
    start_runtime, start_gmail = Mock(return_value=runtime), Mock(return_value=gmail)
    monkeypatch.setattr(supervisor, "_start_runtime_worker", start_runtime)
    monkeypatch.setattr(supervisor, "_start_gmail_worker", start_gmail)
    monkeypatch.setattr(supervisor, "_email_runtime_heartbeat", lambda: None)
    monkeypatch.setattr(supervisor, "_wait_for_database_recovery", lambda safety: stopped.set() or False)
    monkeypatch.setattr(supervisor, "_stop_daemon", Mock())
    monkeypatch.setattr(supervisor, "_stop_process", Mock())
    supervisor._run_workers(Namespace(poll_seconds=300, restart_delay=10), safety, [])
    assert start_runtime.call_count == start_gmail.call_count == 1
