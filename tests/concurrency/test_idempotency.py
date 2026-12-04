import asyncio
import sqlite3

from voiceguard.orchestration.service import AuditService
from voiceguard.persistence.sqlite import SQLiteAuditStore
from voiceguard.schemas.call import CallRequest


def test_concurrent_duplicate_submissions_finalize_once(tmp_path) -> None:
    service = AuditService(SQLiteAuditStore(tmp_path / "concurrent.sqlite3"))
    call = CallRequest(
        call_id="concurrent-call",
        turns=[{"turn_id": "t1", "speaker": "customer", "text": "Same payload."}],
    )

    async def submit_repeatedly():
        return await asyncio.gather(*(service.audit_call(call, "one-key") for _ in range(12)))

    results = asyncio.run(submit_repeatedly())

    with sqlite3.connect(tmp_path / "concurrent.sqlite3") as connection:
        audit_count = connection.execute("SELECT COUNT(*) FROM audits").fetchone()[0]

    assert len({result.audit_id for result in results}) == 1
    assert audit_count == 1
    assert all(result.status == "REVIEW" for result in results)
