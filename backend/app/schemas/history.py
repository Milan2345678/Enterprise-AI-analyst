"""Conversation history response schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class ConversationMessage(BaseModel):
    id: int
    role: Literal["user", "assistant", "tool"]
    content: str
    metadata: dict
    created_at: datetime
