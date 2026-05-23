import os
import io

from app.worker.celery_app import celery_app
from app.models.document import Document, DocumentStatus
from app.core.config import settings
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Synchronous DB engine shared by all tasks in this worker process
sync_url = settings.SQLALCHEMY_DATABASE_URI.replace("postgresql+asyncpg://", "postgresql://")
sync_engine = create_engine(sync_url, pool_pre_ping=True)
SyncSessionLocal = sessionmaker(bind=sync_engine)


def _update_status(document_id: str, status: DocumentStatus):
    """Update document status in Postgres — always safe to call."""
    try:
        with SyncSessionLocal() as s:
            doc = s.query(Document).filter(Document.id == document_id).first()
            if doc:
                doc.status = status
                s.commit()
    except Exception as e:
        print(f"[TASK] Status update failed for {document_id}: {e}")


def _get_doc(document_id: str):
    """Return (document_title, notebook_id, file_path) from DB."""
    try:
        with SyncSessionLocal() as s:
            doc = s.query(Document).filter(Document.id == document_id).first()
            if doc:
                return (
                    doc.title or "Unknown Document",
                    str(doc.notebook_id) if doc.notebook_id else "c0000000-0000-0000-0000-000000000000",
                    doc.file_path,
                )
    except Exception as e:
        print(f"[TASK] DB fetch failed: {e}")
    return "Unknown Document", "c0000000-0000-0000-0000-000000000000", None


def _set_file_path(document_id: str, file_path: str):
    try:
        with SyncSessionLocal() as s:
            doc = s.query(Document).filter(Document.id == document_id).first()
            if doc:
                doc.file_path = file_path
                doc.status = DocumentStatus.processing
                s.commit()
    except Exception as e:
        print(f"[TASK] file_path update failed: {e}")


# ────────────────────────────────────────────────────────────────────────────
@celery_app.task(name="app.worker.tasks.ingest_document")
def ingest_document_task(
    document_id: str,
    file_path: str,
    file_type: str,
    notebook_id: str,
    minio_object_name: str = None,
    content_type: str = "application/octet-stream",
):
    """
    Main document ingestion task.

    Fast-return flow (uploads_tmp/):
      1. Stream file from shared temp dir → MinIO (no double-buffer in RAM)
      2. Update DB file_path
      3. Parse text using the optimised parsers in ingestion.py
      4. Chunk → embed (batched, memory-safe) → store in Qdrant

    Legacy flow (direct MinIO path):
      Delegates to process_document() which downloads + runs the same pipeline.
    """
    from app.rag.ingestion import (
        parse_pdf, parse_docx, parse_pptx,
        chunk_text, embed_and_store,
    )
    from app.core.storage import get_minio_client, ensure_bucket_exists

    try:
        if file_path.startswith("uploads_tmp/"):
            # ── New fast-return flow ──────────────────────────────────────
            tmp_path = f"/app/{file_path}"
            if not os.path.exists(tmp_path):
                raise FileNotFoundError(f"Temp file not found: {tmp_path}")

            # ── Mark as processing IMMEDIATELY so UI shows progress ───────
            _update_status(document_id, DocumentStatus.processing)

            file_size = os.path.getsize(tmp_path)
            print(f"[INGEST] Processing '{file_type}' — {file_size:,} bytes from {tmp_path}")

            # Fetch document title from DB
            document_title, _, _ = _get_doc(document_id)

            ft = file_type.lower()

            # ── Parse directly from disk — NO MinIO round-trip needed ─────
            # Reading from local disk is orders of magnitude faster than
            # uploading to MinIO and then downloading again.
            print(f"[INGEST] Parsing '{ft}' directly from disk…")
            with open(tmp_path, "rb") as fh:
                file_bytes = fh.read()

            if ft == "pdf":
                text = parse_pdf(file_bytes)
            elif ft == "docx":
                text = parse_docx(file_bytes)
            elif ft == "pptx":
                text = parse_pptx(file_bytes)
            else:
                # txt, csv, md, json, etc.
                text = file_bytes.decode("utf-8", errors="ignore")

            # Free raw bytes as soon as parsing is done
            del file_bytes
            import gc; gc.collect()

            if not text.strip():
                raise ValueError(f"No text extracted from '{document_title}'")

            print(f"[INGEST] Extracted {len(text):,} chars from '{document_title}'")

            chunks = chunk_text(text)
            del text; gc.collect()

            if not chunks:
                raise ValueError("Chunker produced 0 chunks")

            # ── Embed + store BEFORE MinIO upload so Qdrant is populated fast
            embed_and_store(chunks, document_id, notebook_id, document_title)

            # ── Now stream to MinIO for long-term storage ─────────────────
            minio = get_minio_client()
            bucket = "sourcemind-documents"
            obj_name = minio_object_name or f"uploads/{document_id}.{file_type}"
            ensure_bucket_exists(minio, bucket)

            file_size = os.path.getsize(tmp_path)  # re-stat in case it changed
            with open(tmp_path, "rb") as fh:
                minio.put_object(
                    bucket_name=bucket,
                    object_name=obj_name,
                    data=fh,
                    length=file_size,
                    content_type=content_type,
                )
            real_path = f"{bucket}/{obj_name}"
            print(f"[INGEST] Streamed to MinIO: {real_path}")

            # Update DB with real MinIO path
            _set_file_path(document_id, real_path)

            # Clean up temp file — free disk space immediately
            try:
                os.remove(tmp_path)
            except Exception as e:
                print(f"[INGEST] Could not remove temp file: {e}")

            _update_status(document_id, DocumentStatus.done)
            print(f"[INGEST] ✓ '{document_title}' — {len(chunks)} chunks ingested")

        else:
            # ── Legacy MinIO-path flow ────────────────────────────────────
            _update_status(document_id, DocumentStatus.processing)
            from app.rag.ingestion import process_document
            process_document(document_id, file_path, file_type, notebook_id)
            _update_status(document_id, DocumentStatus.done)

    except Exception as e:
        print(f"[INGEST] ✗ document {document_id}: {e}")
        _update_status(document_id, DocumentStatus.error)
        raise  # re-raise so Celery marks the task as FAILURE


# ────────────────────────────────────────────────────────────────────────────
@celery_app.task(name="app.worker.tasks.ingest_youtube_task")
def ingest_youtube_task(document_id: str, url: str):
    """
    Fetch YouTube transcript (API first, Whisper fallback) and ingest.
    Updates the document title to the actual video title.
    """
    from app.rag.youtube import get_youtube_transcript
    from app.rag.ingestion import chunk_text, embed_and_store

    print(f"[YOUTUBE] Starting — doc={document_id} url={url}")
    try:
        _update_status(document_id, DocumentStatus.processing)

        transcript, video_title = get_youtube_transcript(url)

        if not transcript or len(transcript.strip()) < 50:
            raise ValueError("Transcript too short or empty")

        # Update title + fetch notebook_id from DB in one query
        notebook_id = "c0000000-0000-0000-0000-000000000000"
        try:
            with SyncSessionLocal() as s:
                doc = s.query(Document).filter(Document.id == document_id).first()
                if doc:
                    doc.title = video_title
                    s.commit()
                    if doc.notebook_id:
                        notebook_id = str(doc.notebook_id)
        except Exception as e:
            print(f"[YOUTUBE] DB update warning: {e}")

        chunks = chunk_text(transcript)
        embed_and_store(chunks, document_id, notebook_id, document_title=video_title)
        _update_status(document_id, DocumentStatus.done)
        print(f"[YOUTUBE] ✓ '{video_title}' — {len(chunks)} chunks")

    except Exception as e:
        print(f"[YOUTUBE] ✗ {e}")
        _update_status(document_id, DocumentStatus.error)
        raise


# ────────────────────────────────────────────────────────────────────────────
@celery_app.task(name="app.worker.tasks.ingest_text_task")
def ingest_text_task(document_id: str, title: str):
    """
    Read pasted text from MinIO (stored by the API endpoint) and ingest.
    No large payloads through Redis — only document_id travels via the queue.
    """
    from app.core.storage import get_minio_client
    from app.rag.ingestion import chunk_text, embed_and_store

    print(f"[TEXT] Starting — doc={document_id} title='{title}'")
    try:
        _update_status(document_id, DocumentStatus.processing)

        document_title, notebook_id, file_path = _get_doc(document_id)
        if not file_path:
            raise ValueError("file_path not found in DB")

        bucket = "sourcemind-documents"
        obj_name = file_path.split(f"{bucket}/", 1)[-1] if f"{bucket}/" in file_path else file_path

        minio = get_minio_client()
        resp = minio.get_object(bucket, obj_name)
        text = resp.read().decode("utf-8", errors="ignore")
        resp.close()
        resp.release_conn()

        if not text.strip():
            raise ValueError("Text content is empty")

        print(f"[TEXT] {len(text):,} chars for '{title}'")

        full_text = f"Document Title: {title}\n\n{text}"
        chunks = chunk_text(full_text)

        if not chunks:
            raise ValueError("No chunks generated")

        embed_and_store(chunks, document_id, notebook_id, document_title=title)
        _update_status(document_id, DocumentStatus.done)
        print(f"[TEXT] ✓ '{title}' — {len(chunks)} chunks")

    except Exception as e:
        print(f"[TEXT] ✗ {e}")
        _update_status(document_id, DocumentStatus.error)
        raise
