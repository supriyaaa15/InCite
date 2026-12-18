import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.collection import CollectionCreateRequest, CollectionDetailResponse, CollectionRenameRequest, CollectionResponse
from app.services import collection_service, deletion_service
from app.services.collection_service import CollectionNotFoundError

router = APIRouter(prefix="/collections", tags=["collections"])


@router.post("", response_model=CollectionResponse, status_code=status.HTTP_201_CREATED)
def create_collection(
    payload: CollectionCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return collection_service.create_collection(db, user_id=current_user.id, name=payload.name)


@router.get("", response_model=list[CollectionResponse])
def list_collections(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return collection_service.list_collections(db, user_id=current_user.id)


@router.get("/{collection_id}", response_model=CollectionDetailResponse)
def get_collection(
    collection_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        collection = collection_service.get_owned_collection(db, current_user.id, collection_id)
        return CollectionDetailResponse(id=collection.id, name=collection.name, created_at=collection.created_at,
                                        visual_qa_enabled=settings.VISUAL_QA_ENABLED)
    except CollectionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")


@router.patch("/{collection_id}", response_model=CollectionResponse)
def rename_collection(
    collection_id: uuid.UUID,
    payload: CollectionRenameRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return collection_service.rename_collection(db, current_user.id, collection_id, payload.name)
    except CollectionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found") from None


@router.delete("/{collection_id}", status_code=status.HTTP_202_ACCEPTED,
               responses={204: {"description": "Cleanup already complete"}})
def delete_collection(
    collection_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        completed = deletion_service.request_deletion(db, current_user.id, collection_id=collection_id)
    except deletion_service.DeletionTargetNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    if completed:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return {"status": "cleanup_pending"}
