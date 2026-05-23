from typing import Optional
from pydantic import BaseModel
import uuid
from datetime import datetime

class WorkspaceBase(BaseModel):
    name: str

class WorkspaceCreate(WorkspaceBase):
    pass

class WorkspaceUpdate(BaseModel):
    name: Optional[str] = None

class WorkspaceInDBBase(WorkspaceBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime

    model_config = {"from_attributes": True}

class Workspace(WorkspaceInDBBase):
    pass
