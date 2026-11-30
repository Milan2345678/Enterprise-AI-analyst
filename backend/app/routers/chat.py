"""Synchronous and server-sent-event chat endpoints."""

import json
import logging
from collections.abc import Iterator
from secrets import token_urlsafe
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.agent.graph import run_chat, stream_chat
from app.db.history import ConversationAccessDenied, get_conversation_messages, verify_conversation_access
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.history import ConversationMessage

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["chat"])
bearer_scheme = HTTPBearer(auto_error=False)


def _conversation_token(
    request: ChatRequest,
    credentials: HTTPAuthorizationCredentials | None,
) -> str:
    if request.conversation_id is None:
        return token_urlsafe(32)
    if credentials is None or not verify_conversation_access(
        request.conversation_id,
        credentials.credentials,
    ):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return credentials.credentials


@router.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    http_request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> ChatResponse:
    """Run the full analyst graph and return structured results."""
    return run_chat(
        request,
        _conversation_token(request, credentials),
        getattr(http_request.state, "request_id", None),
    )


@router.post("/chat/stream")
def chat_stream(
    request: ChatRequest,
    http_request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> StreamingResponse:
    """Stream graph progress and the final structured answer over SSE."""
    access_token = _conversation_token(request, credentials)

    def events() -> Iterator[str]:
        try:
            for event_name, payload in stream_chat(
                request,
                access_token,
                getattr(http_request.state, "request_id", None),
            ):
                yield f"event: {event_name}\ndata: {json.dumps(payload, default=str)}\n\n"
        except Exception as error:
            logger.warning(
                "Streaming analyst request failed; error_type=%s",
                type(error).__name__,
            )
            error = {"message": "The analysis could not be completed or saved. Check the service and try again."}
            yield f"event: error\ndata: {json.dumps(error)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations/{conversation_id}", response_model=list[ConversationMessage])
def conversation_history(
    conversation_id: UUID,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> list[dict]:
    """Return messages only to the holder of this conversation's bearer token."""
    if credentials is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    try:
        return get_conversation_messages(conversation_id, credentials.credentials)
    except ConversationAccessDenied:
        raise HTTPException(status_code=404, detail="Conversation not found.") from None
