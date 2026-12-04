import asyncio
import sqlite3

import pytest

from voiceguard.orchestration.service import AuditService, IdempotencyConflict
from voiceguard.persistence.sqlite import SQLiteAuditStore
from voiceguard.schemas.call import CallRequest


def make_call(text: str = "A synthetic call.") -> CallRequest:
    return CallRequest.model_validate(
        {
            "call_id": "idempotency-call",
            "turns": [{"turn_id": "t1", "speaker": "customer", "text": text}],
        }
    )


def test_identical_request_returns_original_audit(tmp_path) -> None:
    service = AuditService(SQLiteAuditStore(tmp_path / "audit.sqlite3"))

    first = asyncio.run(service.audit_call(make_call(), "key-1"))
    second = asyncio.run(service.audit_call(make_call(), "key-1"))

    assert first.audit_id == second.audit_id
    assert second.status == "REVIEW"


def test_sqlite_store_uses_write_ahead_logging(tmp_path) -> None:
    database_path = tmp_path / "wal.sqlite3"

    SQLiteAuditStore(database_path)

    with sqlite3.connect(database_path) as connection:
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
    assert journal_mode.lower() == "wal"


def test_reused_key_with_different_payload_is_rejected(tmp_path) -> None:
    service = AuditService(SQLiteAuditStore(tmp_path / "audit.sqlite3"))
    asyncio.run(service.audit_call(make_call(), "key-1"))

    with pytest.raises(IdempotencyConflict):
        asyncio.run(service.audit_call(make_call("Different text."), "key-1"))


def test_persisted_audit_history_cannot_be_updated_or_deleted(tmp_path) -> None:
    database_path = tmp_path / "audit.sqlite3"
    service = AuditService(SQLiteAuditStore(database_path))
    result = asyncio.run(service.audit_call(make_call(), "sensitive-looking-key"))

    with sqlite3.connect(database_path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="audit records are immutable"):
            connection.execute(
                "UPDATE audits SET reason = 'changed' WHERE audit_id = ?",
                (result.audit_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="audit records are immutable"):
            connection.execute("DELETE FROM audits WHERE audit_id = ?", (result.audit_id,))
        stored_key = connection.execute(
            "SELECT idempotency_key FROM audits WHERE audit_id = ?",
            (result.audit_id,),
        ).fetchone()[0]

    assert stored_key != "sensitive-looking-key"
    assert len(stored_key) == 64
