from typing import Generator
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import jwt
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
import uuid

from app.core.config import settings
from app.db.database import AsyncSessionLocal
from app.models.user import User
from app.schemas.token import TokenPayload

from app.models.workspace import Workspace
from app.models.notebook import Notebook

reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login"
)

async def get_db() -> Generator:
    async with AsyncSessionLocal() as session:
        yield session

async def get_current_user(
    db: AsyncSession = Depends(get_db)
) -> User:
    # 1. Fetch or create dummy user
    dummy_user_id = uuid.UUID("a0000000-0000-0000-0000-000000000000")
    result = await db.execute(select(User).where(User.id == dummy_user_id))
    user = result.scalars().first()
    if not user:
        # Check if user with this email exists with a different ID (e.g., old 00000000-... dummy ID)
        email_result = await db.execute(select(User).where(User.email == "dummy@example.com"))
        existing_email_user = email_result.scalars().first()
        if existing_email_user:
            # Delete any existing documents, notebooks, and workspaces owned/associated with this user to avoid FK violations
            from app.models.document import Document
            
            # Find and delete workspaces
            ws_res = await db.execute(select(Workspace).where(Workspace.owner_id == existing_email_user.id))
            old_workspaces = ws_res.scalars().all()
            for ows in old_workspaces:
                # Find and delete notebooks in workspace
                nb_res = await db.execute(select(Notebook).where(Notebook.workspace_id == ows.id))
                old_notebooks = nb_res.scalars().all()
                for onb in old_notebooks:
                    # Delete documents in notebook
                    doc_res = await db.execute(select(Document).where(Document.notebook_id == onb.id))
                    for odoc in doc_res.scalars().all():
                        await db.delete(odoc)
                    await db.delete(onb)
                await db.delete(ows)
            await db.delete(existing_email_user)
            await db.commit()

        user = User(
            id=dummy_user_id,
            email="dummy@example.com",
            hashed_password="dummy_password",
            full_name="Dummy User",
            is_active=True
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

    # 2. Fetch or create dummy workspace
    dummy_workspace_id = uuid.UUID("b0000000-0000-0000-0000-000000000000")
    ws_result = await db.execute(select(Workspace).where(Workspace.id == dummy_workspace_id))
    workspace = ws_result.scalars().first()
    if not workspace:
        workspace = Workspace(
            id=dummy_workspace_id,
            name="Default Workspace",
            owner_id=dummy_user_id
        )
        db.add(workspace)
        await db.commit()
        await db.refresh(workspace)

    # 3. Fetch or create dummy notebook
    dummy_notebook_id = uuid.UUID("c0000000-0000-0000-0000-000000000000")
    nb_result = await db.execute(select(Notebook).where(Notebook.id == dummy_notebook_id))
    notebook = nb_result.scalars().first()
    if not notebook:
        notebook = Notebook(
            id=dummy_notebook_id,
            name="Quantum Mechanics & Superconductors",
            workspace_id=dummy_workspace_id
        )
        db.add(notebook)
        await db.commit()
        await db.refresh(notebook)

    return user

