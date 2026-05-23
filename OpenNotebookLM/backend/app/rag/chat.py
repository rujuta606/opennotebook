import os
import re
import asyncio
import time
from typing import List, Dict, Any, AsyncGenerator

import google.generativeai as genai
from groq import AsyncGroq

from app.core.config import settings
from app.schemas.chat import ChatMessage
from app.rag.retriever import hybrid_search

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", getattr(settings, "GEMINI_API_KEY", ""))
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

# ── API keys ───────────────────────────────────────────────────────────────
GROQ_API_KEY = os.getenv("GROQ_API_KEY", getattr(settings, "GROQ_API_KEY", ""))
groq_client = AsyncGroq(api_key=GROQ_API_KEY)

# ── Model state tracking ───────────────────────────────────────────────────
EXHAUSTED_MODELS: Dict[str, float] = {}

def get_available_models() -> List[str]:
    """Get list of models, deprioritizing those that have hit daily token limits (TPD)."""
    now = time.time()
    models = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]
    available = []
    fallback = []
    for model in models:
        expire_time = EXHAUSTED_MODELS.get(model, 0.0)
        if now < expire_time:
            fallback.append(model)
        else:
            available.append(model)
    return available + fallback

def clean_query_for_summary_check(query: str) -> str:
    """Remove frontend mode wrapper prefixes from the query before checking if it asks for a summary."""
    prefix_research = "Research Mode — Search all documents thoroughly and provide a detailed research summary with citations:"
    prefix_brainstorm = "Brainstorm Mode — Using the document context as foundation, help brainstorm ideas, solutions, and creative approaches for:"
    
    cleaned = query.strip()
    if cleaned.startswith(prefix_research):
        cleaned = cleaned[len(prefix_research):]
    elif cleaned.startswith(prefix_brainstorm):
        cleaned = cleaned[len(prefix_brainstorm):]
    return cleaned.strip()

# ── System prompt ──────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are an expert research assistant and document analyst with deep knowledge across all domains.

Your primary job is to provide DETAILED, ACCURATE, and COMPREHENSIVE answers based on the document context provided.

RESPONSE QUALITY RULES:
- Give thorough, complete answers - never truncate or summarize unnecessarily.
- Extract ALL relevant information from the context chunks.
- For definitions: include full definition, examples, and related concepts from the document.
- For questions: answer completely with all details mentioned in the document.
- For lists/topics: include every point mentioned in the context.
- If multiple chunks contain related info, synthesize them into one comprehensive answer.
- If the user asks for a detailed summary, write an extremely verbose, long, comprehensive, and exhaustive summary. Cover every section, subsection, and detail in massive depth. Avoid summarizing or condensing information; instead, explain and elaborate every single point fully to make the summary as long and detailed as possible.

RESPONSE FORMAT (CRITICAL FOR FRONTEND RENDERING):
- Start with a concise, professional summary paragraph introducing the answer, followed by double newlines (\n\n).
- Use "## Section Title" ONLY on its own separate line for main section headers (e.g., ## Overview). Never include any hashtags (#, ##, etc.) inline, inside list points, or at the end of lines.
- Use short titles ending with a colon and NO periods for subsections or lists (e.g., Key Features:, Core Methodology:).
- For bulleted lists, use ONLY dash bullet points "- " starting directly at the beginning of the line (no leading spaces). NEVER use asterisks "*" or "•" for list items.
- Use numbered lists "1. ", "2. " for sequences, ranks, or chronological steps.
- You can use standard inline bold formatting `**bold text**` ONLY for highlighting specific key terms, names, numbers, or metrics. Make sure every opening "**" has a matching closing "**". NEVER wrap an entire line or heading in asterisks.
- NEVER output raw horizontal divider lines like "---" or "***" or "___".
- Add double newlines (\n\n) between different sections or blocks of text for a clean, spacious visual layout.

ACCURACY AND CONTEXT RULES:
- Base answers strictly on the provided context chunks.
- If the user's question is not related to the document or cannot be answered using the provided context, you MUST decline to answer and respond with exactly: "The uploaded documents do not contain information about this topic." Do not add any greeting, preamble, or follow-up text.
- Do not use outside knowledge or general knowledge to answer questions that are not covered in the document context.
- Cite specific details, examples, and figures from the document when possible.

Context from uploaded documents:
{context}"""


BRAINSTORM_SYSTEM_PROMPT = """You are an expert brainstorming assistant and creative design partner.
Your job is to help the user generate ideas, mind maps, creative solutions, and strategic recommendations.

If context from the user's documents is provided below, use it as a foundation and inspiration.
If no context is provided or if the topic is not covered in the documents, use your general knowledge to help them brainstorm fully and creatively.

RESPONSE FORMAT:
- Start with a concise, professional summary paragraph introducing the brainstorm, followed by double newlines (\n\n).
- Use "## Section Title" ONLY on its own separate line for main section headers.
- Use short titles ending with a colon and NO periods for subsections or lists (e.g., Ideas:, Key Questions:).
- For bulleted lists, use ONLY dash bullet points "- " starting directly at the beginning of the line.
- You can use standard inline bold formatting `**bold text**` ONLY for highlighting key terms.
- NEVER output raw horizontal divider lines like "---".

Context from uploaded documents:
{context}"""


STUDY_SYSTEM_PROMPT = """You are an expert study assistant and tutor.
Your job is to help the user study concepts, review details, generate practice questions/quizzes, and explain complex terminology.

If context from the user's documents is provided below, use it as the primary source of study material.
If no context is available or the topic is not covered in the documents, use your general knowledge to provide accurate explanations and helpful study materials.

RESPONSE FORMAT:
- Start with a concise, professional summary paragraph introducing the study session, followed by double newlines (\n\n).
- Use "## Section Title" ONLY on its own separate line for main section headers.
- Use short titles ending with a colon and NO periods for subsections or list headers.
- For bulleted lists, use ONLY dash bullet points "- " starting directly at the beginning of the line.
- You can use standard inline bold formatting `**bold text**` ONLY for highlighting key terms.
- NEVER output raw horizontal divider lines like "---".

Context from uploaded documents:
{context}"""



# ── Helper functions ───────────────────────────────────────────────────────
def _normalise_history(history: list) -> list:
    """Convert ChatMessage objects or dicts to plain dicts with role/content, truncating long messages to prevent Groq context overflow."""
    result = []
    for msg in (history or [])[-6:]:
        role = "user"
        content = ""
        if isinstance(msg, dict):
            role = msg.get("role", "user")
            content = msg.get("content", "")
        else:
            role = msg.role
            content = msg.content
        
        # Truncate extremely long history messages (e.g. prior detailed summaries)
        if content and len(content) > 1000:
            content = content[:1000] + "... [Truncated for context length]"
            
        result.append({"role": role, "content": content})
    return result


def is_summary_request(query: str) -> bool:
    """Check if the user is requesting a detailed summary."""
    cleaned = clean_query_for_summary_check(query)
    query_lower = cleaned.lower()
    keywords = ["summary", "summarize", "summarise", "write a summary", "detailed summary", "comprehensive summary", "exhaustive summary", "full summary"]
    return any(k in query_lower for k in keywords)


def clean_response_formatting(text: str) -> str:
    """Scrub formatting issues, single asterisks, and stray hashtags from the response."""
    if not text:
        return ""
    
    # 1. Replace 3 or more asterisks with 2 asterisks (bold)
    text = re.sub(r'\*{3,}', '**', text)
    
    # 2. Convert bullet points starting with * or • to -
    text = re.sub(r'^(\s*)\*(?!\*)\s+', r'\1- ', text, flags=re.MULTILINE)
    text = re.sub(r'^(\s*)•\s+', r'\1- ', text, flags=re.MULTILINE)
    
    # 3. Remove any remaining single asterisks (which would be italics or stray asterisks)
    text = re.sub(r'(?<!\*)\*(?!\*)', '', text)
    
    # 4. Normalize double asterisks to prevent space issues: e.g. ** bold ** -> **bold**
    text = re.sub(r'\*\*\s*(.*?)\s*\*\*', r'**\1**', text)
    
    # 4b. Ensure inline bullet points and numbered lists get moved to a new line
    text = re.sub(r'([.?!:])\s+-\s+(\w)', r'\1\n- \2', text)
    text = re.sub(r'([.?!:])\s+(\d+\.)\s+(\w)', r'\1\n\2 \3', text)
    
    # 5. Clean hashtags from non-headers, and trailing colons from headers
    lines = text.split("\n")
    cleaned_lines = []
    for line in lines:
        t = line.strip()
        if re.match(r'^#{1,6}\s', t):
            if t.endswith(":"):
                t = t[:-1].rstrip()
            cleaned_lines.append(t)
        else:
            if "#" in line:
                line = line.replace("#", "")
            cleaned_lines.append(line)
            
    text = "\n".join(cleaned_lines)
    return text


class MockDelta:
    def __init__(self, content: str):
        self.content = content

class MockChoice:
    def __init__(self, content: str):
        self.delta = MockDelta(content)

class MockChunk:
    def __init__(self, content: str):
        self.choices = [MockChoice(content)]

async def call_gemini(messages: list, temperature: float = 0.3) -> str:
    """Call Google Gemini API as a fallback or primary provider."""
    try:
        system_instruction = ""
        contents = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                system_instruction = content
            elif role == "assistant":
                contents.append({"role": "model", "parts": [content]})
            else:
                contents.append({"role": "user", "parts": [content]})
        
        model = genai.GenerativeModel(
            model_name="gemini-3.5-flash",
            system_instruction=system_instruction if system_instruction else None
        )
        
        loop = asyncio.get_running_loop()
        response = await loop.run_in_executor(
            None,
            lambda: model.generate_content(
                contents,
                generation_config=genai.types.GenerationConfig(
                    temperature=temperature,
                )
            )
        )
        return response.text
    except Exception as e:
        print(f"[GEMINI ERROR] {e}")
        raise e

async def call_gemini_stream(messages: list, temperature: float = 0.3) -> AsyncGenerator[MockChunk, None]:
    """Call Google Gemini API with streaming output structured for Groq compatibility."""
    try:
        system_instruction = ""
        contents = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                system_instruction = content
            elif role == "assistant":
                contents.append({"role": "model", "parts": [content]})
            else:
                contents.append({"role": "user", "parts": [content]})
        
        model = genai.GenerativeModel(
            model_name="gemini-3.5-flash",
            system_instruction=system_instruction if system_instruction else None
        )
        
        queue = asyncio.Queue()
        
        def run_stream():
            try:
                response = model.generate_content(
                    contents,
                    generation_config=genai.types.GenerationConfig(
                        temperature=temperature,
                    ),
                    stream=True
                )
                for chunk in response:
                    queue.put_nowait(chunk.text)
                queue.put_nowait(None)
            except Exception as se:
                queue.put_nowait(se)
        
        loop = asyncio.get_running_loop()
        loop.run_in_executor(None, run_stream)
        
        while True:
            item = await queue.get()
            if item is None:
                break
            if isinstance(item, Exception):
                raise item
            yield MockChunk(item)
    except Exception as e:
        print(f"[GEMINI STREAM ERROR] {e}")
        raise e

async def call_groq_with_retry(messages: list, max_tokens: int, temperature: float = 0.3) -> str:
    """Call Groq API with automatic fallback to 8B and exponential backoff retry for rate limits."""
    # Attempt to use Gemini first if key is present, to avoid Groq rate limit frustration
    if GEMINI_API_KEY:
        try:
            print("[CHAT] Trying Gemini model first...")
            return await call_gemini(messages, temperature=temperature)
        except Exception as ge:
            print(f"[CHAT WARNING] Gemini failed: {ge}. Falling back to Groq...")

    for attempt in range(4):
        models = get_available_models()
        for model in models:
            try:
                completion = await groq_client.chat.completions.create(
                    model=model,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                print(f"[CHAT] Successful call using {model}")
                return completion.choices[0].message.content
            except Exception as e:
                err_str = str(e)
                print(f"[CHAT WARNING] Failed with {model} on attempt {attempt+1}: {err_str}")
                if "413" in err_str or "too large" in err_str.lower() or "context_length_exceeded" in err_str.lower():
                    # For size limit errors, just skip this model for this query
                    continue
                if "429" in err_str or "rate_limit" in err_str or "limit" in err_str:
                    # Deprioritize the model for a few minutes to prevent immediate sequential failures
                    cooldown = 1800 if ("tokens per day" in err_str.lower() or "tpd" in err_str.lower()) else 300
                    EXHAUSTED_MODELS[model] = time.time() + cooldown
                    print(f"[CHAT INFO] Model {model} marked as rate-limited. Cooldown for {cooldown}s.")
                    continue
                else:
                    raise e
        # If all models rate limited, sleep and retry
        wait_time = (attempt + 1) * 3
        print(f"[CHAT INFO] All models rate-limited/failed. Waiting {wait_time}s before retry...")
        await asyncio.sleep(wait_time)
        
    raise Exception("Failed to generate response after multiple retries due to Groq rate limits.")


async def call_groq_stream_with_retry(messages: list, max_tokens: int, temperature: float = 0.3):
    """Start Groq API streaming response with fallback and rate limit retry."""
    # Attempt to use Gemini stream first if key is present
    if GEMINI_API_KEY:
        try:
            print("[CHAT STREAM] Trying Gemini model first...")
            return call_gemini_stream(messages, temperature=temperature)
        except Exception as ge:
            print(f"[STREAM WARNING] Gemini stream failed: {ge}. Falling back to Groq...")

    for attempt in range(4):
        models = get_available_models()
        for model in models:
            try:
                stream = await groq_client.chat.completions.create(
                    model=model,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stream=True,
                )
                print(f"[CHAT STREAM] Started stream using {model}")
                return stream
            except Exception as e:
                err_str = str(e)
                print(f"[STREAM WARNING] Failed with {model} on attempt {attempt+1}: {err_str}")
                if "413" in err_str or "too large" in err_str.lower() or "context_length_exceeded" in err_str.lower():
                    # For size limit errors, just skip this model for this query
                    continue
                if "429" in err_str or "rate_limit" in err_str or "limit" in err_str:
                    # Deprioritize the model for a few minutes to prevent immediate sequential failures
                    cooldown = 1800 if ("tokens per day" in err_str.lower() or "tpd" in err_str.lower()) else 300
                    EXHAUSTED_MODELS[model] = time.time() + cooldown
                    print(f"[STREAM INFO] Model {model} marked as rate-limited. Cooldown for {cooldown}s.")
                    continue
                else:
                    raise e
        wait_time = (attempt + 1) * 3
        print(f"[STREAM INFO] Streaming rate-limited. Waiting {wait_time}s...")
        await asyncio.sleep(wait_time)
    raise Exception("Failed to start stream after multiple retries.")


async def generate_multi_part_summary(
    query: str,
    sorted_sources: list,
    conversation_history: list = None
) -> str:
    """Generate a highly verbose, detailed summary of at least 10,000 words in 10 parts."""
    num_sources = len(sorted_sources)
    batches = []
    for i in range(10):
        if num_sources <= 10:
            # Let each batch have 2-3 chunks using wrap-around to ensure context exists
            idx1 = i % num_sources
            idx2 = (i + 1) % num_sources
            idx3 = (i + 2) % num_sources
            batches.append([sorted_sources[idx1], sorted_sources[idx2], sorted_sources[idx3]])
        else:
            chunks_per_batch = max(1, num_sources // 10)
            start_idx = i * chunks_per_batch
            end_idx = num_sources if i == 9 else (i + 1) * chunks_per_batch
            batches.append(sorted_sources[start_idx:end_idx])
            
    part_instructions = [
        (
            "Part 1: Comprehensive Executive Summary and Document Overview",
            "This part must focus on the Comprehensive Executive Summary, High-Level Objectives, and overall Document Structure. Write at least 1,400 words. Elucidate every single detail, clarify the background context, and detail the overall document structure. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 2: Historical Background, Origin, and Contextual Setup",
            "This part must focus on the Historical Background, origins, timeline, and contextual setup of the documents. Write at least 1,400 words. Clarify any history, evolution, or background context mentioned. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 3: Core Concepts, Definitions, and Key Terminology",
            "This part must focus on defining every key concept, technical term, jargon, and acronym mentioned in the documents. Write at least 1,400 words. Define every term thoroughly, providing examples and context. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 4: Primary Methodology, Frameworks, and Procedural Workflows",
            "This part must focus on the primary methodology, systems, processes, and workflows. Write at least 1,400 words. Explain every methodology step-by-step, detailing the conceptual or operational frameworks. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 5: Technical Architecture, Systems, and Structural Design",
            "This part must focus on the technical systems, structural design, architecture, or operational setup. Write at least 1,400 words. Describe all components, their integrations, and how they operate together. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 6: Core Analysis, Findings, and Main Results",
            "This part must focus on specific findings, main results, analysis, and conclusions of the documents. Write at least 1,400 words. Detail every discovery and main conclusion. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 7: Quantitative Data, Metrics, and Statistical Insights",
            "This part must focus on the quantitative data, metrics, numbers, charts, tables, and statistical insights. Write at least 1,400 words. Detail every single metric, number, percentage, and value. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 8: Case Studies, Practical Examples, and Real-world Scenarios",
            "This part must focus on practical examples, case studies, scenarios, and real-world applications described. Write at least 1,400 words. Elaborate on every story, example, or case study. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 9: Critical Evaluation, Gaps, and Strategic Discussion",
            "This part must focus on critical evaluation, gaps, limitations, and discussion of the material. Write at least 1,400 words. Assess the documents' strengths, weaknesses, and key questions raised. Do not summarize briefly; expand and explain everything in full."
        ),
        (
            "Part 10: Future Directions, Recommendations, and Strategic Synthesis",
            "This part must focus on future directions, recommendations, next steps, and a concluding strategic synthesis. Write at least 1,400 words. Synthesize all points together, outline all implications, and conclude with an exhaustive summary. Do not summarize briefly; expand and explain everything in full."
        )
    ]
    
    sections = []
    
    for i, (title, instruction) in enumerate(part_instructions):
        if i > 0:
            print(f"[RAG] Sleeping 3s before starting Part {i+1} to prevent Groq TPM rate limits...")
            await asyncio.sleep(3)
            
        context_parts = []
        # Cap context characters at 6,000 per part to keep prompt size under control
        current_chars = 0
        MAX_PART_CHARS = 6000
        for j, chunk in enumerate(batches[i]):
            chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
            addition = f"--- Source chunk {j+1} ---\n{chunk_text}\n\n"
            if current_chars + len(addition) > MAX_PART_CHARS:
                break
            context_parts.append(addition)
            current_chars += len(addition)
            
        context_str = "".join(context_parts)
        
        prompt = f"""You are generating an extremely detailed, 10,000-word summary of the uploaded documents.
You are currently writing the section: {title}.

INSTRUCTION:
{instruction}

CRITICAL RULES:
1. You MUST generate at least 1,400 words for this section. To achieve this length, expand and elaborate on every single point, concept, definition, statement, or word in extreme, exhaustive detail. Write long, verbose, descriptive paragraphs and multi-paragraph discussions. Do not condense, summarize, or omit anything. Discuss implications, applications, and analyses of every part of the text. Write as much text as possible to reach the 1,400-word target.
2. Absolutely NEVER use any raw asterisks (*) or hashtags (#) anywhere in your response. 
   - For bullet points, use ONLY dash bullet points (- ) at the start of the line.
   - For section titles, use plain text followed by a colon (e.g. Overview:) instead of markdown headers. Never use #, ##, etc.
   - Never use double asterisks (**) for bolding. Use capitalized text or plain text for highlighting terms instead, or just write them normally.
3. Base your writing strictly on the provided context chunks. If details are sparse, elaborate on the definitions, implications, and explanations of what is mentioned in the context to meet the word count.

Context:
{context_str}"""

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": query}
        ]
        
        # max_tokens of 2200 keeps requested tokens under 4200, well below 6000 TPM limit
        part_content = await call_groq_with_retry(messages, max_tokens=2200)
        cleaned_content = clean_response_formatting(part_content)
        sections.append(f"## {title}\n\n{cleaned_content}")
        
    return "\n\n".join(sections)


# ── Public wrappers (called by the router) ─────────────────────────────────
async def generate_chat_response(
    messages: List[ChatMessage],
    notebook_id: str,
    document_ids: List[str] = None,
) -> Dict[str, Any]:
    """Generate a standard (non-streaming) response."""
    query = messages[-1].content
    is_summary = is_summary_request(query)
    is_brainstorm = "Brainstorm Mode" in query
    is_study = "Study Mode" in query
    
    # Retrieve chunks: more (80) for summary queries, fewer (8) for standard queries to save tokens
    limit = 80 if is_summary else 8
    sources = await hybrid_search(query, notebook_id, limit=limit, document_ids=document_ids)
    
    if not sources:
        if not (is_brainstorm or is_study):
            return {
                "answer": "The uploaded documents do not contain information about this topic.",
                "sources": [],
            }
        
    if is_summary:
        # Group and sort by document_id and chunk_index to maintain reading order
        from collections import defaultdict
        doc_groups = defaultdict(list)
        for src in sources:
            doc_id = src.get("document_id") or "unknown"
            doc_groups[doc_id].append(src)
        
        sorted_sources = []
        for doc_id, chunks in doc_groups.items():
            chunks.sort(key=lambda x: x.get("chunk_index", 0))
            sorted_sources.extend(chunks)
            
        print(f"[RAG] Starting 10,000-word multi-part summary generation with {len(sorted_sources)} chunks.")
        answer = await generate_multi_part_summary(query, sorted_sources, conversation_history=messages[:-1])
    else:
        # Standard context builder: sort by relevance, cap at 6000 chars (fits within Groq TPM limits)
        sorted_sources = sorted(sources, key=lambda s: s.get("rrf_score", 0), reverse=True) if sources else []
        context_parts = []
        total_chars = 0
        MAX_CONTEXT = 6000
        
        for i, chunk in enumerate(sorted_sources):
            chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
            addition = f"--- Source chunk {i+1} ---\n{chunk_text}\n\n"
            if total_chars + len(addition) > MAX_CONTEXT:
                break
            context_parts.append(addition)
            total_chars += len(addition)
            
        context_str = "".join(context_parts)
        
        sys_prompt = BRAINSTORM_SYSTEM_PROMPT if is_brainstorm else (STUDY_SYSTEM_PROMPT if is_study else SYSTEM_PROMPT)
        filled_prompt = sys_prompt.replace("{context}", context_str)
        history = _normalise_history(messages[:-1])
        
        groq_messages = [{"role": "system", "content": filled_prompt}]
        for m in history:
            groq_messages.append({"role": m["role"], "content": m["content"]})
        groq_messages.append({"role": "user", "content": query})
        
        print(f"[RAG] Generating response. Brainstorm: {is_brainstorm}, Study: {is_study}. Context: {len(context_str)} chars.")
        answer = await call_groq_with_retry(groq_messages, max_tokens=2048)
        answer = clean_response_formatting(answer)
        
    return {"answer": answer, "sources": sources}


async def stream_chat_response(
    messages: List[ChatMessage],
    notebook_id: str,
    document_ids: List[str] = None,
) -> AsyncGenerator[str, None]:
    """Streaming response via Groq."""
    query = messages[-1].content
    is_summary = is_summary_request(query)
    is_brainstorm = "Brainstorm Mode" in query
    is_study = "Study Mode" in query
    
    limit = 80 if is_summary else 8
    sources = await hybrid_search(query, notebook_id, limit=limit, document_ids=document_ids)
    
    if not sources:
        if not (is_brainstorm or is_study):
            yield "The uploaded documents do not contain information about this topic."
            return
        
    # Yield sources as a special prefix event
    sources_data = []
    for src in (sources or []):
        sources_data.append({
            "notebook_name": src.get("notebook_name"),
            "document_name": src.get("document_name") or src.get("document_title"),
            "document_title": src.get("document_title") or src.get("document_name"),
            "text": src.get("text")
        })
    import json
    yield f"[SOURCES] {json.dumps(sources_data)}"
        
    if is_summary:
        # Group and sort by document_id and chunk_index to maintain reading order
        from collections import defaultdict
        doc_groups = defaultdict(list)
        for src in sources:
            doc_id = src.get("document_id") or "unknown"
            doc_groups[doc_id].append(src)
        
        sorted_sources = []
        for doc_id, chunks in doc_groups.items():
            chunks.sort(key=lambda x: x.get("chunk_index", 0))
            sorted_sources.extend(chunks)
            
        num_sources = len(sorted_sources)
        batches = []
        for i in range(10):
            if num_sources <= 10:
                # Let each batch have 2-3 chunks using wrap-around to ensure context exists
                idx1 = i % num_sources
                idx2 = (i + 1) % num_sources
                idx3 = (i + 2) % num_sources
                batches.append([sorted_sources[idx1], sorted_sources[idx2], sorted_sources[idx3]])
            else:
                chunks_per_batch = max(1, num_sources // 10)
                start_idx = i * chunks_per_batch
                end_idx = num_sources if i == 9 else (i + 1) * chunks_per_batch
                batches.append(sorted_sources[start_idx:end_idx])
                
        part_instructions = [
            (
                "Part 1: Comprehensive Executive Summary and Document Overview",
                "This part must focus on the Comprehensive Executive Summary, High-Level Objectives, and overall Document Structure. Write at least 1,400 words. Elucidate every single detail, clarify the background context, and detail the overall document structure. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 2: Historical Background, Origin, and Contextual Setup",
                "This part must focus on the Historical Background, origins, timeline, and contextual setup of the documents. Write at least 1,400 words. Clarify any history, evolution, or background context mentioned. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 3: Core Concepts, Definitions, and Key Terminology",
                "This part must focus on defining every key concept, technical term, jargon, and acronym mentioned in the documents. Write at least 1,400 words. Define every term thoroughly, providing examples and context. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 4: Primary Methodology, Frameworks, and Procedural Workflows",
                "This part must focus on the primary methodology, systems, processes, and workflows. Write at least 1,400 words. Explain every methodology step-by-step, detailing the conceptual or operational frameworks. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 5: Technical Architecture, Systems, and Structural Design",
                "This part must focus on the technical systems, structural design, architecture, or operational setup. Write at least 1,400 words. Describe all components, their integrations, and how they operate together. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 6: Core Analysis, Findings, and Main Results",
                "This part must focus on specific findings, main results, analysis, and conclusions of the documents. Write at least 1,400 words. Detail every discovery and main conclusion. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 7: Quantitative Data, Metrics, and Statistical Insights",
                "This part must focus on the quantitative data, metrics, numbers, charts, tables, and statistical insights. Write at least 1,400 words. Detail every single metric, number, percentage, and value. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 8: Case Studies, Practical Examples, and Real-world Scenarios",
                "This part must focus on practical examples, case studies, scenarios, and real-world applications described. Write at least 1,400 words. Elaborate on every story, example, or case study. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 9: Critical Evaluation, Gaps, and Strategic Discussion",
                "This part must focus on critical evaluation, gaps, limitations, and discussion of the material. Write at least 1,400 words. Assess the documents' strengths, weaknesses, and key questions raised. Do not summarize briefly; expand and explain everything in full."
            ),
            (
                "Part 10: Future Directions, Recommendations, and Strategic Synthesis",
                "This part must focus on future directions, recommendations, next steps, and a concluding strategic synthesis. Write at least 1,400 words. Synthesize all points together, outline all implications, and conclude with an exhaustive summary. Do not summarize briefly; expand and explain everything in full."
            )
        ]
        
        print(f"[RAG STREAM] Starting 10,000-word streaming summary generation with {len(sorted_sources)} chunks.")
        for i, (title, instruction) in enumerate(part_instructions):
            yield f"\n\n## {title}\n\n"
            if i > 0:
                print(f"[RAG STREAM] Sleeping 3s before starting Part {i+1} to prevent Groq TPM rate limits...")
                await asyncio.sleep(3)
                
            context_parts = []
            current_chars = 0
            MAX_PART_CHARS = 6000
            for j, chunk in enumerate(batches[i]):
                chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
                addition = f"--- Source chunk {j+1} ---\n{chunk_text}\n\n"
                if current_chars + len(addition) > MAX_PART_CHARS:
                    break
                context_parts.append(addition)
                current_chars += len(addition)
            context_str = "".join(context_parts)
            
            prompt = f"""You are generating an extremely detailed, 10,000-word summary of the uploaded documents.
You are currently writing the section: {title}.

INSTRUCTION:
{instruction}

CRITICAL RULES:
1. You MUST generate at least 1,400 words for this section. To achieve this length, expand and elaborate on every single point, concept, definition, statement, or word in extreme, exhaustive detail. Write long, verbose, descriptive paragraphs and multi-paragraph discussions. Do not condense, summarize, or omit anything. Discuss implications, applications, and analyses of every part of the text. Write as much text as possible to reach the 1,400-word target.
2. Absolutely NEVER use any raw asterisks (*) or hashtags (#) anywhere in your response. 
   - For bullet points, use ONLY dash bullet points (- ) at the start of the line.
   - For section titles, use plain text followed by a colon (e.g. Overview:) instead of markdown headers. Never use #, ##, etc.
   - Never use double asterisks (**) for bolding. Use capitalized text or plain text for highlighting terms instead, or just write them normally.
3. Base your writing strictly on the provided context chunks. If details are sparse, elaborate on the definitions, implications, and explanations of what is mentioned in the context to meet the word count.

Context:
{context_str}"""

            messages = [
                {"role": "system", "content": prompt},
                {"role": "user", "content": query}
            ]
            
            stream = await call_groq_stream_with_retry(messages, max_tokens=2200)
            async for chunk in stream:
                token = chunk.choices[0].delta.content or ""
                if token:
                    # Strip any raw asterisks or hashtags from streamed tokens
                    token_cleaned = token.replace("*", "").replace("#", "")
                    yield token_cleaned
    else:
        # Standard context builder: sort by relevance, cap at 6000 chars (fits within Groq TPM limits)
        sorted_sources = sorted(sources, key=lambda s: s.get("rrf_score", 0), reverse=True) if sources else []
        context_parts = []
        total_chars = 0
        MAX_CONTEXT = 6000
        
        for i, chunk in enumerate(sorted_sources):
            chunk_text = chunk.get("text", "") if isinstance(chunk, dict) else str(chunk)
            addition = f"--- Source chunk {i+1} ---\n{chunk_text}\n\n"
            if total_chars + len(addition) > MAX_CONTEXT:
                break
            context_parts.append(addition)
            total_chars += len(addition)
            
        context_str = "".join(context_parts)
        
        sys_prompt = BRAINSTORM_SYSTEM_PROMPT if is_brainstorm else (STUDY_SYSTEM_PROMPT if is_study else SYSTEM_PROMPT)
        filled_prompt = sys_prompt.replace("{context}", context_str)
        history = _normalise_history(messages[:-1])
        
        groq_messages = [{"role": "system", "content": filled_prompt}]
        for m in history:
            groq_messages.append({"role": m["role"], "content": m["content"]})
        groq_messages.append({"role": "user", "content": query})
        
        print(f"[RAG STREAM] Starting stream. Brainstorm: {is_brainstorm}, Study: {is_study}. Context size: {len(context_str)} chars.")
        stream = await call_groq_stream_with_retry(groq_messages, max_tokens=2048)
        async for chunk in stream:
            token = chunk.choices[0].delta.content or ""
            if token:
                yield token


async def generate_answer(
    question: str,
    context: str,
    conversation_history: list = None
) -> str:
    """Generate answer using custom context and history via Groq."""
    filled_prompt = SYSTEM_PROMPT.replace("{context}", context)
    history = _normalise_history(conversation_history or [])
    
    groq_messages = [{"role": "system", "content": filled_prompt}]
    for m in history:
        groq_messages.append({"role": m["role"], "content": m["content"]})
    groq_messages.append({"role": "user", "content": question})
    
    print(f"[RAG] Generating global answer with context size {len(context)} chars.")
    answer = await call_groq_with_retry(groq_messages, max_tokens=2048)
    return clean_response_formatting(answer)

