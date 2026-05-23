from typing import Optional
from pydantic import BaseModel
import uuid
from datetime import datetime

class NotebookBase(BaseModel):
    name: str

class NotebookCreate(NotebookBase):
    workspace_id: uuid.UUID

class NotebookUpdate(BaseModel):
    name: Optional[str] = None

class NotebookInDBBase(NotebookBase):
    id: uuid.UUID
    workspace_id: uuid.UUID
    created_at: datetime

    model_config = {"from_attributes": True}

class Notebook(NotebookInDBBase):
    pass
