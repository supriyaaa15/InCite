import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.chat import ChatRequest, ChatResponse, ChatSessionRenameRequest, ChatSessionResponse, MessageResponse
from app.services import chat_service, visual_qa
from app.services.chat_service import ChatSessionNotFoundError, ChatStorageUnavailable, SessionCollectionMismatchError
from app.services.collection_service import CollectionNotFoundError
from app.services.retrieval_service import RetrievalUnavailable

router = APIRouter(tags=["chat"])


@router.post("/collections/{collection_id}/chat", response_model=ChatResponse)
def send_message(
    collection_id: uuid.UUID,
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        if payload.visual is not None:
            if not payload.message.strip() or len(payload.message.encode("utf-8")) > 1000 or "\x00" in payload.message:
                raise HTTPException(status_code=422, detail="Use a visual question of 1 to 1,000 UTF-8 bytes.")
            return visual_qa.send_visual_message(db, current_user.id, collection_id,
                                                 payload.message, payload.session_id, payload.visual)
        (
            session,
            answer,
            reasoning,
            citations,
            confidence,
            follow_up_questions,
            recommended_documents,
            comparison_sections,
            assistant_message_id,
            is_conversational,
            source_attribution_unavailable,
        ) = chat_service.send_message(
            db,
            user_id=current_user.id,
            collection_id=collection_id,
            message_text=payload.message,
            session_id=payload.session_id,
        )
    except visual_qa.VisualQAUnavailable:
        raise HTTPException(status_code=403, detail="Visual Q&A is disabled or consent was not given.") from None
    except visual_qa.VisualQABusy:
        raise HTTPException(status_code=503, detail="Visual Q&A is busy. Try again shortly.") from None
    except RetrievalUnavailable:
        raise HTTPException(status_code=503, detail="Document search is temporarily unavailable. Please try again later.") from None
    except ChatStorageUnavailable:
        raise HTTPException(status_code=503, detail="Chat is temporarily unavailable. Please try again later.") from None
    except CollectionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    except ChatSessionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")
    except SessionCollectionMismatchError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="session_id belongs to a different collection",
        )

    return ChatResponse(
        # Rollback of a failed diagnostic write may expire ORM attributes.
        # The persisted session identity is available without a database read.
        session_id=inspect(session).identity[0],
        assistant_message_id=assistant_message_id,
        message=answer,
        reasoning=reasoning,
        citations=citations,
        confidence=confidence,
        follow_up_questions=follow_up_questions,
        recommended_documents=recommended_documents,
        comparison_sections=comparison_sections,
        is_conversational=is_conversational,
        source_attribution_unavailable=source_attribution_unavailable,
    )


@router.get("/sessions", response_model=list[ChatSessionResponse])
def list_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return chat_service.list_sessions(db, current_user.id)


@router.get("/sessions/{session_id}/messages", response_model=list[MessageResponse])
def get_session_messages(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        messages = chat_service.list_messages(db, current_user.id, session_id)
        return [visual_qa.restore_citation_regions(message) for message in messages]
    except ChatSessionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")


@router.patch("/sessions/{session_id}", response_model=ChatSessionResponse)
def rename_session(
    session_id: uuid.UUID,
    payload: ChatSessionRenameRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return chat_service.rename_session(db, current_user.id, session_id, payload.title)
    except ChatSessionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found") from None


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        chat_service.delete_session(db, current_user.id, session_id)
    except ChatSessionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")
