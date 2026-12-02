"""Verify multipart delivery and continuous polling without external services."""

import json

from config import settings
from integration import backend_client
from nlp.provider_budget import ProviderBudget
from tests.test_run_pipeline import inbox, raw_email, run_args
import main as cli


def test_multipart_sends_original_and_removes_local_paths(tmp_path, monkeypatch):
    original = tmp_path / "job-example" / "fake-msg-001" / "poster.pdf"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"synthetic PDF bytes")
    monkeypatch.setattr(backend_client, "ROOT", tmp_path)
    monkeypatch.setattr(settings, "BACKEND_MODE", "http")
    monkeypatch.setattr(settings, "BACKEND_API_URL", "https://example.invalid/nlp-ingest")
    monkeypatch.setattr(settings, "BACKEND_API_TOKEN", "synthetic-token")

    def post(url, *, files, headers, **options):
        parts = dict(files)
        body = json.loads(parts["payload"][1])
        assert body["record"]["source"]["attachment_storage_path"] is None
        assert body["attachments"][0]["primary"] is True
        assert str(tmp_path) not in json.dumps(body)
        assert parts["file_0"][1].read() == b"synthetic PDF bytes"
        assert headers["Idempotency-Key"] == "fake-msg-001:1"
        assert headers["Authorization"] == "Bearer synthetic-token"
        from types import SimpleNamespace
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(backend_client.requests, "post", post)
    payload = {
        "schema_version": "1.0",
        "source": {"attachment_storage_path": str(original)},
        "processing": {"status": "ready"},
        "_local_attachments": [{"storage_path": str(original), "filename": "poster.pdf",
                                "file_type": "application/pdf", "extraction_status": "success"}],
    }
    assert backend_client.send_opportunity(payload, "fake-msg-001:1")["accepted"]
    rejected = backend_client.send_opportunity(payload, "different-message:1")
    assert rejected["error"] == "attachment_upload_input_invalid"


def test_poll_reset_preserves_provider_limits(monkeypatch):
    monkeypatch.setenv("GEMINI_REQUESTS_PER_MINUTE", "1")
    now = [100.0]
    budget = ProviderBudget(mode="gemini", clock=lambda: now[0])
    budget.consume("gemini")
    budget.start_poll()
    assert budget.remaining == 3
    assert not budget.available("gemini")
    now[0] += 60
    assert budget.available("gemini")


def test_watch_continues_after_poll_budget_is_used(inbox, tmp_path, monkeypatch, capsys):
    from unittest.mock import Mock

    messages, _, poll, _ = inbox
    messages.clear()
    messages["fake-msg-001"] = raw_email("fake-msg-001", subject="Library hours")
    messages["fake-msg-002"] = raw_email("fake-msg-002", subject="Library hours")
    monkeypatch.setattr(cli, "sleep", Mock(side_effect=[None, KeyboardInterrupt()]))
    monkeypatch.setenv("GEMINI_REQUEST_LIMIT", "1")
    assert cli.main([*run_args(tmp_path), "--watch"]) == 0
    assert poll.call_count == 2
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["tally"]["not_an_opportunity"] == 2

def test_new_only_watcher_sees_later_message_without_fetching_history(inbox, tmp_path, monkeypatch, capsys):
    messages, fetch, poll, _ = inbox
    incoming = "new-inbox-message"
    messages[incoming] = raw_email(incoming, subject="Library hours")
    observed = []

    def search(service, senders, limit, *, query_extra):
        observed.append(query_extra)
        return [] if len(observed) == 1 else [incoming]

    def sleep_once(interval):
        if len(observed) == 2:
            raise KeyboardInterrupt

    poll.side_effect = search
    monkeypatch.setattr(cli, "sleep", sleep_once)
    monkeypatch.setattr(cli, "time", lambda: 12345)
    assert cli.main([*run_args(tmp_path), "--watch", "--new-only", "--show-progress", "--interval", "120"]) == 0
    assert observed == ["after:12345", "after:12345"]
    assert [call.args[1] for call in fetch.call_args_list] == [incoming]
    output = capsys.readouterr().out
    assert output.count("Watcher started.") == 1
    assert "Checking every 120 seconds (new mail only; mock handoff)" in output
    assert '"not_an_opportunity": 1' in output
