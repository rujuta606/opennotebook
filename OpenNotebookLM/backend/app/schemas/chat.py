from typing import List, Optional, Dict, Any
from pydantic import BaseModel

class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str

class ChatRequest(BaseModel):
    notebook_id: str
    document_ids: Optional[List[str]] = None
    
    # Original format (legacy)
    messages: Optional[List[ChatMessage]] = None
    
    # New format
    message: Optional[str] = None
    history: Optional[List[ChatMessage]] = []

class ChatResponse(BaseModel):
    answer: str
    sources: Optional[List[Dict[str, Any]]] = None
