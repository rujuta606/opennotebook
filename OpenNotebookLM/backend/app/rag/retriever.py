from typing import List, Dict, Any
import numpy as np
from rank_bm25 import BM25Okapi
from qdrant_client.models import Filter, FieldCondition, MatchValue

from app.rag.ingestion import embed_model, qdrant_client, VECTOR_COLLECTION, COLLECTION_NAME

def tokenize(text: str) -> List[str]:
    """Simple tokenization by lowercase and alphanumeric splitting."""
    return text.lower().translate(str.maketrans("", "", '!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~')).split()

async def hybrid_search(query: str, notebook_id: str, limit: int = 20, document_ids: List[str] = None) -> List[Dict[str, Any]]:
    """
    Perform hybrid retrieval:
    1. Vector search in Qdrant.
    2. BM25 keyword search over all chunks in the notebook.
    3. RRF (Reciprocal Rank Fusion) to combine and rerank results.
    """
    # Safety Check: check if the vector collection exists in Qdrant. If not, return empty results.
    try:
        collections = qdrant_client.get_collections().collections
        if not any(c.name == VECTOR_COLLECTION for c in collections):
            print(f"[hybrid_search] Collection '{VECTOR_COLLECTION}' does not exist yet. Returning empty list.")
            return []
    except Exception as qe:
        print(f"[hybrid_search] Error checking Qdrant collections: {qe}")
        return []

    # Create the notebook_id filter
    filter_cond = Filter(
        must=[
            FieldCondition(
                key="notebook_id",
                match=MatchValue(value=notebook_id)
            )
        ]
    )

    # 1. Vector Search
    query_vector = list(embed_model.embed([query]))[0]
    vector_results = qdrant_client.search(
        collection_name=VECTOR_COLLECTION,
        query_vector=query_vector.tolist(),
        query_filter=filter_cond,
        limit=100   # fetch more candidates before RRF re-ranking
    )

    # Minimum cosine similarity to consider a chunk relevant.
    # Below this threshold the question is not about the uploaded documents.
    MIN_RELEVANCE_SCORE = 0.20  # lowered: large docs have spread-out content that scores lower

    # Convert vector results to standard format — drop low-relevance hits
    vector_hits = []
    for hit in vector_results:
        if hit.score < MIN_RELEVANCE_SCORE:
            continue  # skip chunks that don't match the query at all
        vector_hits.append({
            "id": hit.id,
            "text": hit.payload.get("text", ""),
            "document_id": hit.payload.get("document_id", ""),
            "document_title": hit.payload.get("document_title", ""),
            "notebook_id": hit.payload.get("notebook_id", ""),
            "chunk_index": hit.payload.get("chunk_index", 0),
            "score": hit.score
        })

    # If no chunks meet the relevance threshold, the question is off-topic
    if not vector_hits:
        print(f"[hybrid_search] No relevant chunks found (all scores below {MIN_RELEVANCE_SCORE})")
        return []

    # 2. BM25 Keyword Search
    # Fetch all chunks for this notebook
    all_records = []
    offset = None
    # Fetch all in a loop up to 5000 chunks
    for _ in range(5):
        records, next_offset = qdrant_client.scroll(
            collection_name=VECTOR_COLLECTION,
            scroll_filter=filter_cond,
            limit=1000,
            with_payload=True,
            with_vectors=False,
            offset=offset
        )
        all_records.extend(records)
        if not next_offset:
            break
        offset = next_offset

    if not all_records:
        return vector_hits[:limit]

    # Build corpus for BM25
    corpus_texts = [rec.payload.get("text", "") for rec in all_records]
    tokenized_corpus = [tokenize(txt) for txt in corpus_texts]
    
    tokenized_query = tokenize(query)
    
    bm25 = BM25Okapi(tokenized_corpus)
    bm25_scores = bm25.get_scores(tokenized_query)
    
    # Sort BM25 results
    bm25_hits = []
    for idx, score in enumerate(bm25_scores):
        if score > 0:  # Only consider positive match scores
            rec = all_records[idx]
            bm25_hits.append({
                "id": rec.id,
                "text": rec.payload.get("text", ""),
                "document_id": rec.payload.get("document_id", ""),
                "document_title": rec.payload.get("document_title", ""),
                "notebook_id": rec.payload.get("notebook_id", ""),
                "chunk_index": rec.payload.get("chunk_index", 0),
                "score": float(score)
            })
    
    # Sort by BM25 score descending
    bm25_hits.sort(key=lambda x: x["score"], reverse=True)

    # Filter by specific document IDs if provided
    if document_ids is not None:
        doc_ids_set = set(str(d) for d in document_ids)
        vector_hits = [h for h in vector_hits if str(h.get("document_id")) in doc_ids_set]
        bm25_hits = [h for h in bm25_hits if str(h.get("document_id")) in doc_ids_set]

    # 3. Reciprocal Rank Fusion (RRF)
    # RRF constant k
    k = 60
    rrf_scores = {}
    
    # Track document info by ID
    doc_info = {}
    for hit in vector_hits:
        doc_info[hit["id"]] = hit
    for hit in bm25_hits:
        doc_info[hit["id"]] = hit

    # Vector ranking scores
    for rank, hit in enumerate(vector_hits):
        rrf_scores[hit["id"]] = rrf_scores.get(hit["id"], 0.0) + (1.0 / (k + rank + 1))

    # BM25 ranking scores
    for rank, hit in enumerate(bm25_hits):
        rrf_scores[hit["id"]] = rrf_scores.get(hit["id"], 0.0) + (1.0 / (k + rank + 1))

    # Sort final merged results by RRF score descending.
    # Use up to 40 fused candidates before selecting the top `limit` results
    # so that RRF has a broad pool to rerank from even when limit=20.
    RRF_CANDIDATE_POOL = 40
    sorted_merged = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)

    results = []
    for doc_id, rrf_score in sorted_merged[:RRF_CANDIDATE_POOL]:
        info = doc_info[doc_id]
        results.append({
            "id": info["id"],
            "text": info["text"],
            "document_id": info["document_id"],
            "document_title": info.get("document_title", ""),
            "notebook_id": info["notebook_id"],
            "chunk_index": info["chunk_index"],
            "rrf_score": rrf_score
        })

    # Trim to the requested limit after RRF fusion over 40 candidates
    results = results[:limit]

    # After getting chunks, trim if total context is too large.
    # 40 000 chars gives Gemini (128k context) plenty of room while staying
    # well within Groq's 32k practical limits — more context = better answers.
    final_chunks = []
    total_chars = 0
    for chunk in results:
        chunk_text = str(chunk)
        if total_chars + len(chunk_text) > 40000:
            break
        final_chunks.append(chunk)
        total_chars += len(chunk_text)
    return final_chunks


def global_hybrid_search(query: str, limit: int = 20) -> list:
    """Search across ALL documents without notebook filter"""
    # Embed query using pre-loaded embed_model to avoid reloading ONNX weights
    query_embedding = list(embed_model.embed([query]))[0]
    
    # Search WITHOUT any notebook filter
    results = qdrant_client.search(
        collection_name=COLLECTION_NAME,
        query_vector=query_embedding.tolist(),
        limit=limit,
        with_payload=True,
    )
    
    chunks = []
    for result in results:
        payload = result.payload or {}
        chunks.append({
            "text": payload.get("text", ""),
            "document_id": payload.get("document_id", ""),
            "notebook_id": payload.get("notebook_id", ""),
            "score": result.score,
        })
    
    return chunks

