"""Background thread that drains the Supabase ingest queue."""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass

import httpx

from openf1.client import OpenF1Client, PermanentRequestError
from openf1.planner import IngestConfig, expand_after_fetch
from openf1.rate_limit import DualWindowRateLimiter
from openf1.supabase_store import SupabaseStore

logger = logging.getLogger(__name__)

_worker_lock = threading.Lock()
_active: WorkerHandle | None = None


@dataclass
class Settings:
    supabase_url: str
    supabase_key: str
    base_url: str


class WorkerHandle:
    """Control handle for the daemon thread started by :func:`start_worker`."""

    def __init__(
        self,
        thread: threading.Thread,
        stop_event: threading.Event,
        limiter: DualWindowRateLimiter,
    ) -> None:
        self._thread = thread
        self._stop_event = stop_event
        self.limiter = limiter

    def stop(self, timeout: float = 30.0) -> None:
        """Ask the worker to finish the current job, then join the thread."""
        self._stop_event.set()
        self._thread.join(timeout=timeout)

    @property
    def is_running(self) -> bool:
        return self._thread.is_alive()


def load_settings() -> Settings:
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    base_url = os.environ.get("OPENF1_BASE_URL", "https://api.openf1.org/v1").strip()
    if not url or not key:
        raise RuntimeError(
            "Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in a .env file at the project root. "
            "See .env.example. Use the service role key so the notebook can write with RLS enabled."
        )
    return Settings(supabase_url=url, supabase_key=key, base_url=base_url)


def start_worker(supabase_url: str, supabase_key: str, config: IngestConfig) -> WorkerHandle:
    """Start one daemon thread. Returns immediately so the notebook stays usable.

    A second call while the thread is alive raises ``RuntimeError``. Two workers
    would each keep their own rate limiter and exceed 3 requests/second and
    30 requests/minute combined.
    """
    global _active
    with _worker_lock:
        if _active is not None and _active.is_running:
            raise RuntimeError(
                "An ingestion worker is already running in this process. Call handle.stop() first."
            )
        stop_event = threading.Event()
        limiter = DualWindowRateLimiter(
            per_second=config.per_second,
            per_minute=config.per_minute,
        )
        thread = threading.Thread(
            target=_run_worker,
            name="openf1-ingest",
            kwargs={
                "supabase_url": supabase_url,
                "supabase_key": supabase_key,
                "config": config,
                "stop_event": stop_event,
                "limiter": limiter,
            },
            daemon=True,
        )
        thread.start()
        _active = WorkerHandle(thread, stop_event, limiter)
        return _active


def _run_worker(
    *,
    supabase_url: str,
    supabase_key: str,
    config: IngestConfig,
    stop_event: threading.Event,
    limiter: DualWindowRateLimiter,
) -> None:
    from supabase import create_client

    http: httpx.Client | None = None
    try:
        supabase = create_client(supabase_url, supabase_key)
        store = SupabaseStore(supabase)
        http = httpx.Client(
            headers={
                "User-Agent": "f1-openf1-ingestion/0.1",
                "Accept": "application/json",
            },
            timeout=120.0,
            follow_redirects=True,
        )
        api = OpenF1Client(store, limiter, base_url=config.base_url, http=http)
        idle_logged = False
        store.reset_running_jobs()
        logger.info(
            "worker started years=%s tiers=%s limits=%s/s %s/min",
            config.years,
            config.tiers,
            config.per_second,
            config.per_minute,
        )
        while not stop_event.is_set():
            job = store.claim_next_job()
            if job is None:
                if not idle_logged:
                    logger.info("no pending jobs; worker is idle and will keep watching")
                    idle_logged = True
                stop_event.wait(2.0)
                continue
            idle_logged = False
            endpoint = job.get("endpoint")
            try:
                body = api.fetch(endpoint, job.get("params") or {})
                store.complete_job(job["id"])
                logger.info(
                    "completed endpoint=%s rows=%s attempts=%s",
                    endpoint,
                    len(body),
                    job.get("attempts"),
                )
            except PermanentRequestError as exc:
                logger.error("permanent failure endpoint=%s id=%s: %s", endpoint, job.get("id"), exc)
                store.fail_or_requeue(job["id"], config.max_attempts, str(exc), config.max_attempts)
                continue
            except Exception as exc:
                logger.exception("job failed endpoint=%s id=%s", endpoint, job.get("id"))
                store.fail_or_requeue(
                    job["id"],
                    int(job.get("attempts") or 1),
                    str(exc),
                    config.max_attempts,
                )
                continue
            try:
                expand_after_fetch(store, config, job, body)
            except Exception:
                logger.exception(
                    "fetched %s but failed to enqueue follow-up jobs; run seed_jobs again to resume",
                    endpoint,
                )
    except Exception:
        logger.exception("worker crashed")
    finally:
        if http is not None:
            http.close()
        logger.info("worker stopped")
