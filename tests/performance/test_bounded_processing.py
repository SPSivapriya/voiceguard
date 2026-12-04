import asyncio

import pytest

from voiceguard.orchestration.service import AuditService
from voiceguard.persistence.sqlite import SQLiteAuditStore
from voiceguard.schemas.call import CallRequest


def test_audit_many_rejects_invalid_concurrency(tmp_path) -> None:
    service = AuditService(SQLiteAuditStore(tmp_path / "benchmark.sqlite3"))

    with pytest.raises(ValueError, match="at least one"):
        asyncio.run(service.audit_many([], concurrency=0))


def test_audit_many_records_each_call_with_bounded_workers(tmp_path) -> None:
    service = AuditService(SQLiteAuditStore(tmp_path / "benchmark.sqlite3"))
    calls = [
        CallRequest(
            call_id=f"bounded-{index}",
            turns=[{"turn_id": "t1", "speaker": "agent", "text": "Synthetic."}],
        )
        for index in range(8)
    ]

    results = asyncio.run(service.audit_many(calls, concurrency=2))

    assert len(results) == 8
    assert {result.status for result in results} == {"REVIEW"}
