from typing import Optional
from pydantic import BaseModel
import uuid
from datetime import datetime
from app.models.document import DocumentStatus

class DocumentBase(BaseModel):
    title: str

class DocumentCreate(DocumentBase):
    notebook_id: uuid.UUID
    file_type: str
    file_path: str

class DocumentUpdate(BaseModel):
    title: Optional[str] = None
    status: Optional[DocumentStatus] = None

class DocumentInDBBase(DocumentBase):
    id: uuid.UUID
    notebook_id: uuid.UUID
    file_path: str
    file_type: str
    status: DocumentStatus
    created_at: datetime

    model_config = {"from_attributes": True}

class Document(DocumentInDBBase):
    pass
