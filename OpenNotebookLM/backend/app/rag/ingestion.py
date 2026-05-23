import io
import gc
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Iterator

import fitz          # PyMuPDF
import docx
from pptx import Presentation
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
from fastembed import TextEmbedding

from app.core.config import settings
from app.core.storage import get_minio_client

# ── Global singletons — loaded once, reused for all tasks ───────────────────
import onnxruntime
# Check if CUDA is available in ONNX Runtime and if a GPU is visible to this container
try:
    has_gpu = "CUDAExecutionProvider" in onnxruntime.get_available_providers()
except Exception:
    has_gpu = False

if has_gpu:
    try:
        embed_model = TextEmbedding("BAAI/bge-small-en-v1.5", threads=4, providers=["CUDAExecutionProvider"])
        print("[INGEST] Initialized TextEmbedding on GPU (CUDA)")
    except Exception as e:
        print(f"[INGEST] Failed to load on GPU, falling back to CPU: {e}")
        embed_model = TextEmbedding("BAAI/bge-small-en-v1.5", threads=4)
else:
    embed_model = TextEmbedding("BAAI/bge-small-en-v1.5", threads=4)
    print("[INGEST] Initialized TextEmbedding on CPU")
qdrant_client = QdrantClient(
    host=settings.QDRANT_HOST,
    port=settings.QDRANT_PORT,
    timeout=60,          # longer timeout for large upserts
    grpc_port=6334,
    prefer_grpc=True,    # gRPC is ~3x faster than HTTP for bulk upserts
)

VECTOR_COLLECTION = "sourcemind_documents"
COLLECTION_NAME   = VECTOR_COLLECTION   # alias used by embed_and_store
EMBED_BATCH_SIZE  = 512   # GPU can handle large batches easily — maximum throughput
UPSERT_BATCH_SIZE = 512   # flush to Qdrant in large batches for speed


# ── Qdrant collection bootstrap ──────────────────────────────────────────────
def init_qdrant():
    """Create the Qdrant collection if it doesn't exist yet."""
    existing = {c.name for c in qdrant_client.get_collections().collections}
    if VECTOR_COLLECTION not in existing:
        qdrant_client.create_collection(
            collection_name=VECTOR_COLLECTION,
            vectors_config=VectorParams(size=384, distance=Distance.COSINE),
        )


# ── Text-quality check ───────────────────────────────────────────────────────
def is_readable_text(text: str) -> bool:
    if len(text) < 50:          # lowered: short-but-valid pages were being dropped
        return False
    alphanumeric = sum(c.isalnum() or c.isspace() for c in text)
    return (alphanumeric / len(text)) > 0.45  # lowered: 0.55 was too aggressive


# ── PDF — one worker per page, parallel ─────────────────────────────────────
def _extract_page(page_num: int, file_bytes: bytes) -> tuple[int, str]:
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        text = doc[page_num].get_text().strip()
        doc.close()

        # Removed pytesseract OCR fallback. 
        # OCR on CPU takes ~3-5 seconds per page, causing massive delays for small image-heavy PDFs.
        if not is_readable_text(text):
            text = ""

        return page_num, text
    except Exception as e:
        print(f"[PDF] Page {page_num + 1} error: {e}")
        return page_num, ""


def parse_pdf(file_bytes: bytes) -> str:
    probe = fitz.open(stream=file_bytes, filetype="pdf")
    total = len(probe)
    probe.close()

    print(f"[PDF] Extracting {total} pages in parallel…")
    workers = min(8, max(2, total // 5))
    page_texts = [""] * total

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_extract_page, i, file_bytes): i for i in range(total)}
        done = 0
        for fut in as_completed(futs):
            n, text = fut.result()
            page_texts[n] = text
            done += 1
            if done % 100 == 0:
                gc.collect()
                print(f"[PDF] {done}/{total} pages done")

    result = "\n\n".join(t for t in page_texts if t.strip())
    print(f"[PDF] Extracted {len(result):,} chars from {total} pages")
    return result


# ── DOCX parser — paragraphs + tables ───────────────────────────────────────
def parse_docx(file_bytes: bytes) -> str:
    d = docx.Document(io.BytesIO(file_bytes))
    parts: List[str] = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if row_txt:
                parts.append(row_txt)
    return "\n".join(parts)


# ── PPTX parser — labelled slides ───────────────────────────────────────────
def parse_pptx(file_bytes: bytes) -> str:
    prs = Presentation(io.BytesIO(file_bytes))
    parts: List[str] = []
    for n, slide in enumerate(prs.slides, 1):
        texts = [s.text.strip() for s in slide.shapes if hasattr(s, "text") and s.text.strip()]
        if texts:
            parts.append(f"[Slide {n}]\n" + "\n".join(texts))
    return "\n\n".join(parts)


# ── Chunker — Optimized for massive documents (20M+ words) ──────────────────
def chunk_text(text: str) -> List[str]:
    """
    Split into overlapping chunks.
    For massive documents, LangChain's RecursiveCharacterTextSplitter is too slow
    (recursive regex on 100MB takes forever). We use a lightning-fast sliding window
    for giant texts, and LangChain for normal texts.

    Chunk size is 2000 chars (was 1500) for richer context per chunk.
    Overlap is 250 chars (was 150) so sentences don't get cut mid-thought.
    MAX_CHUNKS is 2000 (was 500) sampled with a diversity-preserving strategy
    that keeps front/middle/end sections of the document intact.
    """
    if not text or len(text.strip()) < 50:
        return []

    text = text.strip()
    chunk_size = 4000   # large window → rich context per chunk → fewer chunks needed → faster + better
    chunk_overlap = 200 # enough overlap to avoid cutting mid-sentence
    chunks = []

    if len(text) > 1_000_000:
        # Lightning-fast sliding window for giant files (> 1MB text)
        print(f"[CHUNK] Fast sliding-window chunking {len(text):,} chars...")
        step = chunk_size - chunk_overlap
        for i in range(0, len(text), step):
            c = text[i : i + chunk_size].strip()
            if len(c) > 40:
                chunks.append(c)
    else:
        # Smart paragraph-aware chunking for normal files
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            length_function=len,
            separators=["\n\n", "\n", ". ", "! ", "? ", " ", ""],
        )
        chunks = [c.strip() for c in splitter.split_text(text) if len(c.strip()) > 40]

    total_raw = len(chunks)
    print(f"[CHUNK] {total_raw} chunks generated from {len(text):,} chars")

    MAX_CHUNKS = 500   # 500 × 4000 chars = 2M chars covered; GPU handles this in ~30-60s
    if len(chunks) > MAX_CHUNKS:
        import numpy as np
        print(f"[CHUNK] Diversity-sampling {MAX_CHUNKS} from {len(chunks)} chunks")
        # Keep the first 10% (intro), last 10% (conclusion), and sample the middle.
        # Uniform sampling loses the document's beginning and end which are often crucial.
        n = len(chunks)
        head = max(1, MAX_CHUNKS // 10)          # first ~80 chunks
        tail = max(1, MAX_CHUNKS // 10)          # last ~80 chunks
        middle_budget = MAX_CHUNKS - head - tail  # remaining ~640 from body
        idx_head   = list(range(head))
        idx_tail   = list(range(n - tail, n))
        idx_middle = np.linspace(head, n - tail - 1, middle_budget, dtype=int).tolist()
        seen = set()
        idx_all = []
        for i in idx_head + idx_middle + idx_tail:
            if i not in seen:
                seen.add(i)
                idx_all.append(i)
        idx_all.sort()
        chunks = [chunks[i] for i in idx_all]

    return chunks


# ── Streaming embedder — yields (text, vector) in EMBED_BATCH_SIZE groups ───
def _iter_embeddings(texts: List[str]) -> Iterator[tuple[str, list]]:
    """Embed texts in memory-safe batches and yield (text, vector) pairs."""
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[start : start + EMBED_BATCH_SIZE]
        vecs = list(embed_model.embed(batch))
        for text, vec in zip(batch, vecs):
            yield text, vec
        del vecs
        gc.collect()


# ── Embed + store — streams embed+upsert in EMBED_BATCH_SIZE groups ──────────
def embed_and_store(
    chunks: List[str],
    document_id: str,
    notebook_id: str,
    document_title: str = None,
):
    import uuid as uuid_lib

    if not chunks:
        print("[EMBED] No chunks to embed")
        return

    total = len(chunks)
    print(f"[EMBED] Streaming embed+upsert for {total} chunks (batch={EMBED_BATCH_SIZE})...")

    init_qdrant()

    uploaded = 0
    for start in range(0, total, EMBED_BATCH_SIZE):
        batch_texts = chunks[start : start + EMBED_BATCH_SIZE]

        # Embed only this small batch — never holds all vectors in RAM at once
        batch_vecs = list(embed_model.embed(batch_texts))

        points = [
            PointStruct(
                id=str(uuid_lib.uuid4()),
                vector=vec.tolist(),
                payload={
                    "text": text,
                    "document_id": str(document_id),
                    "notebook_id": str(notebook_id),
                    "chunk_index": start + i,
                },
            )
            for i, (text, vec) in enumerate(zip(batch_texts, batch_vecs))
        ]

        qdrant_client.upsert(collection_name=COLLECTION_NAME, points=points)
        uploaded += len(points)
        print(f"[EMBED] {uploaded}/{total} chunks embedded & stored")

        # Free batch memory before next iteration
        del batch_vecs, points
        gc.collect()

    print(f"[EMBED] ✓ Complete! {total} vectors stored.")


# ── Main entry point (called by Celery worker) ────────────────────────────────
def process_document(document_id: str, file_path: str, file_type: str, notebook_id: str):
    """
    Legacy MinIO-path flow used by older task routing.
    Downloads file bytes from MinIO, then runs the full pipeline.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.models.document import Document

    sync_url = settings.SQLALCHEMY_DATABASE_URI.replace("postgresql+asyncpg://", "postgresql://")
    engine = create_engine(sync_url)
    Session = sessionmaker(bind=engine)

    document_title = "Unknown Document"
    try:
        with Session() as s:
            doc = s.query(Document).filter(Document.id == document_id).first()
            if doc:
                document_title = doc.title
    except Exception as e:
        print(f"[INGEST] DB title fetch failed: {e}")

    minio = get_minio_client()
    obj_name = file_path.split("sourcemind-documents/")[-1]
    resp = minio.get_object("sourcemind-documents", obj_name)
    file_bytes = resp.read()
    resp.close()
    resp.release_conn()
    print(f"[INGEST] Downloaded {len(file_bytes):,} bytes")

    ft = file_type.lower()
    if ft == "pdf":
        text = parse_pdf(file_bytes)
    elif ft == "docx":
        text = parse_docx(file_bytes)
    elif ft == "pptx":
        text = parse_pptx(file_bytes)
    else:
        text = file_bytes.decode("utf-8", errors="ignore")

    if not text.strip():
        print(f"[INGEST] No text from '{document_title}'")
        return

    chunks = chunk_text(text)
    embed_and_store(chunks, document_id, notebook_id)
