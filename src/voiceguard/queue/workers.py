"""Bounded asyncio workers for durable call jobs."""

import asyncio
import logging
import math
import sqlite3
import uuid

from voiceguard.orchestration.pipeline import EvaluationPipeline, PipelineFailure
from voiceguard.queue.contracts import ClaimedJob
from voiceguard.queue.protocols import DurableCallQueue

_LOGGER = logging.getLogger(__name__)


class WorkerPool:
    """Run a bounded number of workers and finish active jobs on graceful shutdown."""

    def __init__(
        self,
        queue: DurableCallQueue,
        pipeline: EvaluationPipeline,
        *,
        concurrency: int = 4,
        poll_interval_seconds: float = 0.1,
    ) -> None:
        if concurrency < 1:
            raise ValueError("worker concurrency must be positive")
        if not math.isfinite(poll_interval_seconds) or poll_interval_seconds <= 0:
            raise ValueError("poll interval must be finite and positive")
        self.queue = queue
        self.pipeline = pipeline
        self.concurrency = concurrency
        self.poll_interval_seconds = poll_interval_seconds
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._wake_generation = 0
        self._tasks: list[asyncio.Task[None]] = []

    def wake(self) -> None:
        """Signal idle workers that new queue work may be immediately available."""
        self._wake_generation += 1
        self._wake_event.set()

    @property
    def running(self) -> bool:
        return bool(self._tasks) and any(not task.done() for task in self._tasks)

    async def start(self) -> None:
        if self.running:
            return
        self._stop_event.clear()
        self._tasks = [
            asyncio.create_task(self._worker_loop(f"voiceguard-worker-{uuid.uuid4().hex}"))
            for _ in range(self.concurrency)
        ]

    async def stop(self) -> None:
        if not self._tasks:
            return
        self._stop_event.set()
        await asyncio.gather(*self._tasks)
        self._tasks.clear()

    async def _worker_loop(self, worker_id: str) -> None:
        while not self._stop_event.is_set():
            seen_generation = self._wake_generation
            try:
                job = await asyncio.to_thread(self.queue.claim_next, worker_id)
            except sqlite3.Error as error:
                _LOGGER.error(
                    "queue claim failed worker_id=%s error_type=%s",
                    worker_id,
                    type(error).__name__,
                )
                await self._wait_for_work(seen_generation)
                continue
            if job is None:
                await self._wait_for_work(seen_generation)
                continue
            try:
                await self._process_job(job)
            except sqlite3.Error as error:
                _LOGGER.error(
                    "queue state update failed job_id=%s worker_id=%s error_type=%s",
                    job.job_id,
                    worker_id,
                    type(error).__name__,
                )
            except Exception as error:
                _LOGGER.error(
                    "worker infrastructure failure job_id=%s worker_id=%s error_type=%s",
                    job.job_id,
                    worker_id,
                    type(error).__name__,
                )

    async def _process_job(self, job: ClaimedJob) -> None:
        try:
            await self.pipeline.process(
                job.call,
                idempotency_key=job.evaluation_idempotency_key,
            )
        except PipelineFailure as error:
            await asyncio.to_thread(
                self.queue.fail_job,
                job,
                failure_code=error.failure.reason_code,
                retryable=error.failure.retryable,
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            _LOGGER.error(
                "call processing failed job_id=%s error_type=%s",
                job.job_id,
                type(error).__name__,
            )
            await asyncio.to_thread(
                self.queue.fail_job,
                job,
                failure_code=f"worker_{type(error).__name__.lower()}",
                retryable=True,
            )
        else:
            await asyncio.to_thread(self.queue.complete_job, job)

    async def _wait_for_work(self, seen_generation: int) -> None:
        if self._wake_generation != seen_generation:
            return
        self._wake_event.clear()
        if self._wake_generation != seen_generation:
            return
        stop_wait = asyncio.create_task(self._stop_event.wait())
        wake_wait = asyncio.create_task(self._wake_event.wait())
        try:
            done, pending = await asyncio.wait(
                (stop_wait, wake_wait),
                timeout=self.poll_interval_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
            del done
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        except Exception:
            for task in (stop_wait, wake_wait):
                if not task.done():
                    task.cancel()
            raise


__all__ = ["WorkerPool"]
