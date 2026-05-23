from pydantic import BaseModel
from typing import Optional
import uuid
from datetime import datetime

class UserBase(BaseModel):
    email: str
    full_name: Optional[str] = None
    is_active: bool = True

class UserCreate(UserBase):
    password: str

class UserUpdate(UserBase):
    password: Optional[str] = None

class User(UserBase):
    id: uuid.UUID
    created_at: datetime

    class Config:
        from_attributes = True
