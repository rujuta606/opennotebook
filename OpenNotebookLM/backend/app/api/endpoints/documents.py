import uuid
from typing import Any, List
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api import deps
from app.models.user import User
from app.models.notebook import Notebook
from app.models.workspace import Workspace
from app.models.document import Document
from app.schemas.document import Document as DocumentSchema
from app.core.storage import get_minio_client, upload_file_to_minio
from app.worker.tasks import ingest_document_task

router = APIRouter()
MINIO_BUCKET = "sourcemind-documents"

@router.post("/", response_model=DocumentSchema, status_code=status.HTTP_201_CREATED)
async def upload_document(
    notebook_id: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> Any:
    """Upload a document to a notebook. Returns immediately — processing happens in background."""
    import os

    # Map mock/placeholder IDs to valid dummy UUIDs
    if notebook_id in ("nb-1", "default_workspace_id"):
        nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")
    else:
        try:
            nb_uuid = uuid.UUID(notebook_id)
        except ValueError:
            nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")

    # Verify notebook and workspace ownership
    stmt = select(Notebook, Workspace).join(Workspace).where(
        Notebook.id == nb_uuid,
        Workspace.owner_id == current_user.id
    )
    result = await db.execute(stmt)
    row = result.first()
    if not row:
        raise HTTPException(status_code=404, detail="Notebook not found")

    # Determine file extension
    file_ext = file.filename.split(".")[-1].lower() if "." in file.filename else ""

    # Save uploaded file to shared temp directory (/app/uploads_tmp/)
    # Both the backend container and celery_worker container share ./backend:/app
    tmp_dir = "/app/uploads_tmp"
    os.makedirs(tmp_dir, exist_ok=True)
    tmp_filename = f"{uuid.uuid4().hex}.{file_ext}"
    tmp_path = f"{tmp_dir}/{tmp_filename}"

    try:
        file_content = await file.read()
        with open(tmp_path, "wb") as f:
            f.write(file_content)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save upload: {str(e)}")

    # Create document record immediately with a temp placeholder path
    # Celery will update this to the real MinIO path after uploading
    minio_object_name = f"{current_user.id}/{nb_uuid}/{uuid.uuid4()}.{file_ext}"
    document = Document(
        title=file.filename,
        notebook_id=nb_uuid,
        file_path=f"uploads_tmp/{tmp_filename}",   # temporary — Celery will update this
        file_type=file_ext,
        status="pending"
    )
    db.add(document)
    await db.commit()
    await db.refresh(document)

    print(f"[UPLOAD] Saved '{file.filename}' to {tmp_path} ({len(file_content)} bytes). Dispatching Celery task.")

    # Dispatch Celery task immediately — it will handle MinIO upload + ingestion
    try:
        task = ingest_document_task.delay(
            document_id=str(document.id),
            file_path=document.file_path,
            file_type=file_ext,
            notebook_id=str(nb_uuid),
            minio_object_name=minio_object_name,
            content_type=file.content_type or "application/octet-stream"
        )
        print(f"[UPLOAD] Celery task dispatched: {task.id}")
    except Exception as e:
        print(f"[UPLOAD] FAILED to dispatch Celery task: {str(e)}")

    return document


@router.post("/youtube", response_model=DocumentSchema, status_code=status.HTTP_201_CREATED)
async def add_youtube_video(
    request: Request,
    db: AsyncSession = Depends(deps.get_db),
    current_user=Depends(deps.get_current_user),
):
    body = await request.json()
    url = body.get("url")
    notebook_id = body.get("notebook_id", "c0000000-0000-0000-0000-000000000000")

    if not url:
        raise HTTPException(status_code=400, detail="YouTube URL is required")

    # Map mock/placeholder IDs to valid dummy UUIDs
    if notebook_id in ("nb-1", "default_workspace_id"):
        nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")
    else:
        try:
            nb_uuid = uuid.UUID(notebook_id)
        except ValueError:
            nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")

    # Create document record with video title as filename
    document = Document(
        id=uuid.uuid4(),
        title=f"youtube_{uuid.uuid4().hex[:8]}.mp4",
        file_path=f"youtube/{uuid.uuid4().hex}.mp4",
        file_type="mp4",
        notebook_id=nb_uuid,
        status="pending",
    )
    db.add(document)
    await db.commit()
    await db.refresh(document)

    print(f"[YOUTUBE UPLOAD] Created record for YouTube URL: {url} (ID: {document.id})")

    # Dispatch celery task
    from app.worker.tasks import ingest_youtube_task
    ingest_youtube_task.delay(str(document.id), url)

    return document

@router.post("/paste-text", response_model=DocumentSchema, status_code=status.HTTP_201_CREATED)
async def paste_text(
    request: Request,
    db: AsyncSession = Depends(deps.get_db),
    current_user=Depends(deps.get_current_user),
):
    body = await request.json()
    text = body.get("text", "").strip()
    title = body.get("title", "Pasted Text").strip()
    notebook_id = body.get("notebook_id", "c0000000-0000-0000-0000-000000000000")

    if not text:
        raise HTTPException(
            status_code=400, 
            detail="Text content is required"
        )

    # Map mock/placeholder IDs to valid dummy UUIDs
    if notebook_id in ("nb-1", "default_workspace_id"):
        nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")
    else:
        try:
            nb_uuid = uuid.UUID(notebook_id)
        except ValueError:
            nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")

    # Generate the MinIO object path for this text file
    object_name = f"text/{uuid.uuid4().hex}.txt"
    minio_path = f"{MINIO_BUCKET}/{object_name}"

    # Save text directly to MinIO so large texts don't pass through Redis task queue
    try:
        minio_client = get_minio_client()
        text_bytes = text.encode("utf-8")
        upload_file_to_minio(
            client=minio_client,
            bucket_name=MINIO_BUCKET,
            object_name=object_name,
            data=text_bytes,
            content_type="text/plain; charset=utf-8"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Storage error: {str(e)}")

    # Create document record
    document = Document(
        id=uuid.uuid4(),
        title=title or f"pasted_{uuid.uuid4().hex[:8]}.txt",
        notebook_id=nb_uuid,
        status="pending",
        file_path=minio_path,
        file_type="txt",
    )
    db.add(document)
    await db.commit()
    await db.refresh(document)

    print(f"[PASTE TEXT] Saved to MinIO: {minio_path} ({len(text)} chars, ID: {document.id})")

    # Dispatch celery task — only pass IDs, not the full text
    from app.worker.tasks import ingest_text_task
    ingest_text_task.delay(str(document.id), title)

    return document

@router.get("/", response_model=List[DocumentSchema])
async def read_documents_query(
    notebook_id: str = None,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> Any:
    """Retrieve documents, optionally filtered by a specific notebook."""
    if not notebook_id:
        stmt = select(Document).join(Notebook).join(Workspace).where(
            Workspace.owner_id == current_user.id
        )
        result = await db.execute(stmt)
        return result.scalars().all()

    return await read_documents(notebook_id=notebook_id, db=db, current_user=current_user)

@router.get("/notebook/{notebook_id}", response_model=List[DocumentSchema])
async def read_documents(
    notebook_id: str,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> Any:
    """Retrieve documents for a specific notebook."""
    if notebook_id in ("nb-1", "default_workspace_id"):
        nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")
    else:
        try:
            nb_uuid = uuid.UUID(notebook_id)
        except ValueError:
            nb_uuid = uuid.UUID("c0000000-0000-0000-0000-000000000000")

    # Verify notebook ownership
    stmt = select(Notebook, Workspace).join(Workspace).where(
        Notebook.id == nb_uuid,
        Workspace.owner_id == current_user.id
    )
    result = await db.execute(stmt)
    if not result.first():
        raise HTTPException(status_code=404, detail="Notebook not found")

    # Fetch documents
    doc_stmt = select(Document).where(Document.notebook_id == nb_uuid)
    doc_result = await db.execute(doc_stmt)
    return doc_result.scalars().all()

@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: str,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> None:
    """Delete a document, its database record, its MinIO object, and its Qdrant chunks."""
    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid document ID format")

    # Fetch document and verify ownership
    stmt = select(Document).where(Document.id == doc_uuid)
    result = await db.execute(stmt)
    document = result.scalars().first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    # Verify notebook ownership
    nb_stmt = select(Notebook, Workspace).join(Workspace).where(
        Notebook.id == document.notebook_id,
        Workspace.owner_id == current_user.id
    )
    nb_result = await db.execute(nb_stmt)
    if not nb_result.first():
        raise HTTPException(status_code=403, detail="Access denied")

    # 1. Delete from Qdrant
    try:
        from app.rag.ingestion import qdrant_client, VECTOR_COLLECTION
        from qdrant_client.models import Filter, FieldCondition, MatchValue
        qdrant_client.delete(
            collection_name=VECTOR_COLLECTION,
            points_selector=Filter(
                must=[
                    FieldCondition(
                        key="document_id",
                        match=MatchValue(value=str(doc_uuid))
                    )
                ]
            )
        )
    except Exception as qe:
        print(f"[DELETE DOCUMENT] Qdrant delete error: {str(qe)}")

    # 2. Delete from MinIO
    try:
        from app.core.storage import get_minio_client
        minio_client = get_minio_client()
        # Parse bucket and object name from file_path e.g. "sourcemind-documents/userid/notebookid/filename"
        if "/" in document.file_path:
            parts = document.file_path.split("/", 1)
            bucket = parts[0]
            obj_name = parts[1]
            minio_client.remove_object(bucket, obj_name)
    except Exception as me:
        print(f"[DELETE DOCUMENT] MinIO delete error: {str(me)}")

    # 3. Delete from database
    await db.delete(document)
    await db.commit()
