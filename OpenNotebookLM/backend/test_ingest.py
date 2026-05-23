import time
import sys
import os

# Set Python path so it can import app modules
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app.rag.ingestion import chunk_text, embed_and_store

def run_benchmark():
    print("--- INGESTION BENCHMARK START ---")
    
    # 1. Create a large text string of approx 10 million characters (about 10MB)
    print("Generating 10MB of mock text...")
    mock_sentence = "The quick brown fox jumps over the lazy dog. Python is a programming language that lets you work quickly and integrate systems more effectively. "
    # ~150 chars per sentence. We repeat it 70,000 times to get ~10MB of text.
    text_data = mock_sentence * 70000
    print(f"Generated text length: {len(text_data):,} characters (~{len(text_data)/1024/1024:.2f} MB)")
    
    # 2. Benchmark chunking
    t0 = time.time()
    chunks = chunk_text(text_data)
    t_chunk = time.time() - t0
    print(f"Chunking finished in {t_chunk:.3f} seconds. Total chunks generated/sampled: {len(chunks)}")
    
    if not chunks:
        print("Error: No chunks generated!")
        return
        
    # 3. Benchmark embedding and storage
    # We will use dummy notebook and document IDs to avoid messing up any real database references
    doc_id = "00000000-0000-0000-0000-000000000000"
    notebook_id = "00000000-0000-0000-0000-000000000000"
    
    print("Running embedding and storage on Qdrant...")
    t1 = time.time()
    embed_and_store(chunks, doc_id, notebook_id, "Benchmark Document")
    t_embed = time.time() - t1
    
    print(f"Embedding and storage finished in {t_embed:.3f} seconds.")
    print(f"Total pipeline time: {t_chunk + t_embed:.3f} seconds.")
    print("--- INGESTION BENCHMARK END ---")

if __name__ == "__main__":
    run_benchmark()
