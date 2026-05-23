import uuid
from typing import Any, List
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api import deps
from app.models.user import User
from app.models.workspace import Workspace
from app.models.notebook import Notebook
from app.schemas.notebook import Notebook as NotebookSchema

router = APIRouter()

class NotebookCreateRequest(BaseModel):
    name: str

@router.get("/", response_model=List[NotebookSchema])
async def list_notebooks(
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> Any:
    """List all notebooks for the current user."""
    stmt = select(Notebook).join(Workspace).where(Workspace.owner_id == current_user.id)
    result = await db.execute(stmt)
    return result.scalars().all()

@router.get("/workspace/{workspace_id}", response_model=List[NotebookSchema])
async def read_notebooks(
    workspace_id: str,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> Any:
    """Retrieve notebooks for a specific workspace."""
    # First verify the user owns this workspace
    workspace_stmt = select(Workspace).where(Workspace.id == workspace_id, Workspace.owner_id == current_user.id)
    workspace_result = await db.execute(workspace_stmt)
    if not workspace_result.scalars().first():
        raise HTTPException(status_code=404, detail="Workspace not found")

    stmt = select(Notebook).where(Notebook.workspace_id == workspace_id)
    result = await db.execute(stmt)
    return result.scalars().all()

@router.post("/", response_model=NotebookSchema, status_code=status.HTTP_201_CREATED)
async def create_notebook(
    notebook_in: NotebookCreateRequest,
    db: AsyncSession = Depends(deps.get_db),
    current_user: User = Depends(deps.get_current_user)
) -> Any:
    """Create new notebook."""
    dummy_workspace_id = uuid.UUID("b0000000-0000-0000-0000-000000000000")
    notebook = Notebook(
        id=uuid.uuid4(),
        name=notebook_in.name,
        workspace_id=dummy_workspace_id
    )
    db.add(notebook)
    await db.commit()
    await db.refresh(notebook)
    return notebook

@router.delete("/{notebook_id}")
async def delete_notebook(
    notebook_id: uuid.UUID,
    db: AsyncSession = Depends(deps.get_db),
    current_user = Depends(deps.get_current_user),
):
    # First delete all documents in this notebook
    await db.execute(
        text("DELETE FROM documents WHERE notebook_id = :nid"),
        {"nid": notebook_id}
    )
    
    # Then delete the notebook
    notebook = await db.get(Notebook, notebook_id)
    if not notebook:
        raise HTTPException(
            status_code=404, 
            detail="Notebook not found"
        )
    await db.delete(notebook)
    await db.commit()
    return {"message": "Notebook deleted successfully"}
