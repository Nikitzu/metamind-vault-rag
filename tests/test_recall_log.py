"""The recall log line carries the result's confidence band."""

import json

import pytest

from metamind_vault_rag import recall_log


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "recall-log.ndjson"
    monkeypatch.setenv("VAULT_RECALL_LOG_PATH", str(path))
    monkeypatch.setattr(recall_log, "_path_resolved", False)
    return path


def last_line(path):
    return json.loads(path.read_text().splitlines()[-1])


def test_writes_the_band(log_file):
    recall_log.record("q", mode="hybrid", rerank=False, k=5, hits=[{"file": "a.md", "score": 0.03}], confidence="high")

    assert last_line(log_file)["confidence"] == "high"


def test_writes_null_for_an_uncalibrated_vault(log_file):
    recall_log.record("q", mode="hybrid", rerank=False, k=5, hits=[], confidence=None)

    assert last_line(log_file)["confidence"] is None


def test_a_write_error_is_swallowed(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setenv("VAULT_RECALL_LOG_PATH", str(blocker / "log.ndjson"))
    monkeypatch.setattr(recall_log, "_path_resolved", False)

    recall_log.record("q", mode="hybrid", rerank=False, k=5, hits=[], confidence="low")
