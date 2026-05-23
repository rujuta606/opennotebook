from celery import Celery
from app.core.config import settings

broker_url = settings.REDIS_URL or "redis://redis:6379/0"

celery_app = Celery(
    "worker",
    broker=broker_url,
    backend=broker_url,
    include=["app.worker.tasks"],
)

celery_app.autodiscover_tasks(["app.worker"])

celery_app.conf.task_routes = {
    "app.worker.tasks.ingest_document":      {"queue": "ingestion"},
    "app.worker.tasks.ingest_youtube_task":  {"queue": "ingestion"},
    "app.worker.tasks.ingest_text_task":     {"queue": "ingestion"},
}

celery_app.conf.update(
    # ── Serialisation ────────────────────────────────────────────────────
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",

    # ── Timezone ─────────────────────────────────────────────────────────
    timezone="UTC",
    enable_utc=True,

    # ── Time limits ───────────────────────────────────────────────────────
    # 20M-word document ≈ ~120MB text; parallel PDF + embed can take ~5 min.
    # Give 30 min soft / 60 min hard to handle Whisper or huge files safely.
    task_soft_time_limit=1800,   # 30 min — sends SIGTERM, task can clean up
    task_time_limit=3600,        # 60 min — hard kill

    # ── Worker memory management ──────────────────────────────────────────
    # Restart after 10 tasks — large docs leave Python GC residue.
    # 10 is safe; the worker process will be recycled before leaks accumulate.
    worker_max_tasks_per_child=10,

    # ── Concurrency / throughput ──────────────────────────────────────────
    # prefetch=1: don't pull a second task before the first finishes.
    # Critical for large-doc tasks that use most of available RAM.
    worker_prefetch_multiplier=1,

    # ── Reliability ───────────────────────────────────────────────────────
    task_acks_late=True,          # ACK only after task completes (not on receipt)
    task_reject_on_worker_lost=True,  # Re-queue if worker dies mid-task

    # ── Redis broker tuning ───────────────────────────────────────────────
    broker_transport_options={
        "visibility_timeout": 7200,    # 2 h — tasks stay invisible until done
        "socket_keepalive": True,
    },
    result_expires=86400,             # keep results for 24 h then auto-expire
)
