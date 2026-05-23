import uuid
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api import deps
from app.models.user import User
from app.models.notebook import Notebook
from app.models.workspace import Workspace
from app.models.document import Document
from app.schemas.chat import ChatRequest, ChatResponse
from app.rag.chat import generate_chat_response, stream_chat_response, generate_answer

router = APIRouter()

async def verify_notebook_access(notebook_id: str, db: AsyncSession, current_user: User) -> uuid.UUID:
    """Helper to verify user ownership of the notebook. Returns mapped UUID."""
    if notebook_id in ("nb-1", "default_workspace_id"):
        nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")
    else:
        try:
            nb_uuid = uuid.UUID(notebook_id)
        except ValueError:
            nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")

    stmt = select(Notebook, Workspace).join(Workspace).where(
        Notebook.id == nb_uuid,
        Workspace.owner_id == current_user.id
    )
    result = await db.execute(stmt)
    if not result.first():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notebook not found or access denied"
        )
    return nb_uuid

@router.post("/")
async def chat(
    request: ChatRequest,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> Any:
    """Standard non-streaming chat endpoint using notebook context."""
    try:
        nb_uuid = await verify_notebook_access(request.notebook_id, db, current_user)

        question = getattr(request, 'message', None)
        history = getattr(request, 'history', None) or []

        if not question and getattr(request, 'messages', None):
            question = request.messages[-1].content
            history = list(request.messages[:-1])

        if not question:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Message is required"
            )

        # Build a messages list and delegate to the fully-featured generate_chat_response
        # which applies smart context builder, relevance sorting, and 14k char cap.
        from app.schemas.chat import ChatMessage
        messages_list = list(history) + [ChatMessage(role="user", content=question)]

        result = await generate_chat_response(
            messages_list,
            str(nb_uuid),
            document_ids=request.document_ids
        )
        return result

    except Exception as e:
        import traceback
        print(f"[CHAT ERROR] {str(e)}")
        print(traceback.format_exc())
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/stream")
async def chat_stream(
    request: ChatRequest,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> StreamingResponse:
    """Streaming chat endpoint using Server-Sent Events (SSE)."""
    nb_uuid = await verify_notebook_access(request.notebook_id, db, current_user)
    
    question = getattr(request, 'message', None)
    history = getattr(request, 'history', None) or []
    
    if not question and getattr(request, 'messages', None):
        messages_list = request.messages
    else:
        from app.schemas.chat import ChatMessage
        messages_list = []
        for msg in history:
            messages_list.append(msg)
        messages_list.append(ChatMessage(role="user", content=question))
        
    async def event_generator():
        try:
            async for token in stream_chat_response(
                messages_list, 
                str(nb_uuid), 
                document_ids=request.document_ids
            ):
                # Format as SSE data event
                yield f"data: {token}\n\n"
        except Exception as e:
            yield f"data: [ERROR] {str(e)}\n\n"
            
    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/global")
async def global_chat(
    request: Request,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
):
    body = await request.json()
    question = body.get("message", "")
    history = body.get("history", [])
    
    # Search across ALL documents in Qdrant without notebook filter
    from app.rag.retriever import global_hybrid_search
    chunks_with_meta = global_hybrid_search(
        query=question, 
        limit=20
    )
    
    # Build context with source labels
    context_parts = []
    sources = []
    seen_docs = set()
    
    for i, chunk in enumerate(chunks_with_meta):
        doc_id = chunk.get("document_id", "")
        text = chunk.get("text", "")
        
        label = f"[Source {i+1}]"
        context_parts.append(f"{label}\n{text}\n")
        
        if doc_id not in seen_docs:
            seen_docs.add(doc_id)
            sources.append({
                "document_id": doc_id,
                "chunk_preview": text[:100]
            })
            
    # Fetch document titles and notebook names from DB to enrich sources
    if seen_docs:
        doc_uuids = []
        for d_id in seen_docs:
            try:
                doc_uuids.append(uuid.UUID(d_id))
            except ValueError:
                pass
        if doc_uuids:
            stmt = select(Document, Notebook).join(Notebook).where(Document.id.in_(doc_uuids))
            result = await db.execute(stmt)
            meta_map = {}
            for doc, notebook in result.all():
                meta_map[str(doc.id)] = {
                    "document_name": doc.title,
                    "document_title": doc.title,
                    "notebook_name": notebook.name
                }
            for source in sources:
                d_id = source["document_id"]
                if d_id in meta_map:
                    source.update(meta_map[d_id])
    
    context_str = "\n".join(context_parts)
    
    answer = await generate_answer(
        question, 
        context_str,
        conversation_history=history
    )
    
    return {
        "answer": answer,
        "sources": sources,
        "mode": "research"
    }

