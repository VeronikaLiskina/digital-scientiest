"""Opt-in request artifacts must never leak scientific text to public logs."""
import asyncio
import hashlib
import json
import logging

import pytest

from app.services import assistant_diagnostics as diagnostics


@pytest.fixture(autouse=True)
async def prepare_test_database():
    # Pure filesystem/context tests; do not reset the shared integration DB.
    yield


@pytest.fixture(autouse=True)
def clear_audit_environment(monkeypatch):
    monkeypatch.delenv("ASSISTANT_SCIENTIFIC_AUDIT_DIR", raising=False)
    monkeypatch.delenv("ASSISTANT_SCIENTIFIC_AUDIT_QUESTIONS", raising=False)


def enable_audit(monkeypatch, directory, *questions):
    monkeypatch.setenv("ASSISTANT_SCIENTIFIC_AUDIT_DIR", str(directory))
    monkeypatch.setenv("ASSISTANT_SCIENTIFIC_AUDIT_QUESTIONS", ",".join(
        hashlib.sha256(question.encode()).hexdigest() for question in questions))


def artifact(stage="draft", **payload):
    # An assertion gives RED a precise missing-contract failure.
    assert callable(getattr(diagnostics, "record_artifact", None)), "record_artifact is missing"
    diagnostics.record_artifact(stage, **payload)


@pytest.mark.asyncio
@pytest.mark.parametrize("configuration", ["none", "directory_only", "allowlist_only", "empty_allowlist"])
async def test_audit_is_off_without_both_directory_and_nonempty_allowlist(tmp_path, monkeypatch, configuration):
    if configuration in {"directory_only", "empty_allowlist"}:
        monkeypatch.setenv("ASSISTANT_SCIENTIFIC_AUDIT_DIR", str(tmp_path / "audit"))
    if configuration == "allowlist_only":
        monkeypatch.setenv("ASSISTANT_SCIENTIFIC_AUDIT_QUESTIONS", hashlib.sha256(b"Allowed").hexdigest())
    if configuration == "empty_allowlist":
        monkeypatch.setenv("ASSISTANT_SCIENTIFIC_AUDIT_QUESTIONS", " ,  , ")

    @diagnostics.trace_assistant_request
    async def request(*, question):
        artifact(text="PRIVATE_DRAFT")
        return {"answer": "ok"}

    await request(question="Allowed")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_allowed_question_appends_private_artifacts_under_same_trace(tmp_path, monkeypatch, caplog):
    enable_audit(monkeypatch, tmp_path / "audit", "Allowed")
    caplog.set_level(logging.INFO, logger=diagnostics.logger.name)

    @diagnostics.trace_assistant_request
    async def request(*, question):
        artifact(text="PRIVATE_DRAFT")
        artifact("verified", claims=[{"text": "PRIVATE_CLAIM"}])
        return {"answer": "ok", "sources": []}

    assert await request(question="Allowed") == {"answer": "ok", "sources": []}
    files = list((tmp_path / "audit").glob("*.jsonl"))
    assert len(files) == 1
    rows = [json.loads(line) for line in files[0].read_text(encoding="utf-8").splitlines()]
    assert [row["stage"] for row in rows] == ["draft", "verified"]
    assert rows[0]["text"] == "PRIVATE_DRAFT"
    assert rows[1]["claims"] == [{"text": "PRIVATE_CLAIM"}]
    public = [record.assistant_trace for record in caplog.records if hasattr(record, "assistant_trace")]
    assert {row["trace_id"] for row in rows} == {public[0]["trace_id"]}
    assert files[0].stem == public[0]["trace_id"]
    assert all(row["elapsed_ms"] >= 0 and row["timestamp"] for row in rows)
    assert [event["stage"] for event in public] == ["request_started", "request_finished"]
    assert "PRIVATE_DRAFT" not in caplog.text
    assert "PRIVATE_CLAIM" not in caplog.text


@pytest.mark.asyncio
async def test_unrelated_question_cannot_enable_artifacts(tmp_path, monkeypatch):
    enable_audit(monkeypatch, tmp_path / "audit", "Allowed")

    @diagnostics.trace_assistant_request
    async def request(*, question):
        artifact(text="PRIVATE_UNRELATED")
        return {}

    await request(question="Allowed ")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_request_context_is_cleared_after_exception(tmp_path, monkeypatch):
    enable_audit(monkeypatch, tmp_path / "audit", "Allowed")

    @diagnostics.trace_assistant_request
    async def request(*, question):
        artifact(text="INSIDE_REQUEST")
        raise RuntimeError("failed request")

    with pytest.raises(RuntimeError, match="failed request"):
        await request(question="Allowed")
    artifact(text="OUTSIDE_REQUEST")
    files = list((tmp_path / "audit").glob("*.jsonl"))
    assert len(files) == 1
    assert len(files[0].read_text(encoding="utf-8").splitlines()) == 1
    assert diagnostics._active.get() is None


@pytest.mark.asyncio
async def test_concurrent_requests_keep_distinct_audit_contexts(tmp_path, monkeypatch):
    enable_audit(monkeypatch, tmp_path / "audit", "Allowed")

    @diagnostics.trace_assistant_request
    async def request(*, question, marker):
        await asyncio.sleep(0)
        artifact(text=marker)
        return {}

    await asyncio.gather(request(question="Allowed", marker="FIRST"),
                         request(question="Allowed", marker="SECOND"),
                         request(question="Unrelated", marker="DISALLOWED"))
    files = list((tmp_path / "audit").glob("*.jsonl"))
    assert len(files) == 2
    assert {json.loads(path.read_text(encoding="utf-8"))["text"] for path in files} == {"FIRST", "SECOND"}


@pytest.mark.asyncio
async def test_copied_child_context_cannot_write_after_request_finishes(tmp_path, monkeypatch):
    enable_audit(monkeypatch, tmp_path / "audit", "Allowed")
    request_finished = asyncio.Event()
    children = []

    async def delayed_artifact():
        await request_finished.wait()
        artifact(text="AFTER_REQUEST")

    @diagnostics.trace_assistant_request
    async def request(*, question):
        artifact(text="DURING_REQUEST")
        children.append(asyncio.create_task(delayed_artifact()))
        return {}

    await request(question="Allowed")
    request_finished.set()
    await asyncio.gather(*children)
    files = list((tmp_path / "audit").glob("*.jsonl"))
    assert len(files) == 1
    assert [json.loads(line)["text"] for line in files[0].read_text(encoding="utf-8").splitlines()] == ["DURING_REQUEST"]


@pytest.mark.asyncio
async def test_write_failure_records_only_error_type_and_keeps_response(tmp_path, monkeypatch, caplog):
    enable_audit(monkeypatch, tmp_path / "audit", "Allowed")
    caplog.set_level(logging.INFO, logger=diagnostics.logger.name)
    # A real unusable sink exercises filesystem failure without mocking IO.
    (tmp_path / "audit").write_text("not a directory", encoding="utf-8")

    @diagnostics.trace_assistant_request
    async def request(*, question):
        artifact(text="PRIVATE_FAILURE_PAYLOAD")
        return {"answer": "unaffected"}

    assert await request(question="Allowed") == {"answer": "unaffected"}
    errors = [record.assistant_trace for record in caplog.records
              if getattr(record, "assistant_trace", {}).get("stage") == "diagnostic_artifact_error"]
    assert len(errors) == 1
    assert errors[0]["error"] == "FileExistsError"
    assert set(errors[0]) == {"trace_id", "stage", "elapsed_ms", "since_previous_ms", "error"}
    assert "PRIVATE_FAILURE_PAYLOAD" not in caplog.text
    assert str(tmp_path) not in caplog.text


@pytest.mark.asyncio
async def test_nonserializable_artifact_never_breaks_answer_or_logs_payload(tmp_path, monkeypatch, caplog):
    enable_audit(monkeypatch, tmp_path / "audit", "Allowed")
    caplog.set_level(logging.INFO, logger=diagnostics.logger.name)

    @diagnostics.trace_assistant_request
    async def request(*, question):
        artifact(text="PRIVATE_BAD_PAYLOAD", invalid=object())
        return {"answer": "unaffected"}

    assert await request(question="Allowed") == {"answer": "unaffected"}
    assert any(getattr(record, "assistant_trace", {}).get("error") == "TypeError" for record in caplog.records)
    assert "PRIVATE_BAD_PAYLOAD" not in caplog.text
