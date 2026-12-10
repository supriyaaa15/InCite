import uuid
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.observability import event
from app.core.collection_artifacts import collection_artifact_lock
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.document import DocumentStatus
from app.models.user import User
from app.repositories import document_repository
from app.schemas.document import DocumentResponse
from app.services import collection_service, deletion_service, ingestion_service
from app.services.collection_service import CollectionNotFoundError
from app.services.storage_service import UnsafeUploadPath, storage_service
from app.utils.pdf_validator import validate_pdf_file, validate_upload
from app.utils.upload_errors import UploadValidationError

router = APIRouter(tags=["documents"])



@router.post(
    "/collections/{collection_id}/documents",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    collection_id: uuid.UUID,
    file: UploadFile,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Confirms the collection exists AND belongs to this user before
    # accepting the upload — never trust collection_id alone.
    try:
        collection_service.get_owned_collection(db, current_user.id, collection_id)
    except CollectionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")

    # ------------------------------------------------------------------ #
    # Phase 1 — cheap pre-save checks (size limit + MIME/ext hints).     #
    # Runs before writing to disk so we don't waste I/O.                 #
    # ------------------------------------------------------------------ #
    try:
        validate_upload(file)
    except UploadValidationError as exc:
        event("upload_rejected", error_code=exc.error_code.value)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.user_message,
        )

    user_id = current_user.id
    db.rollback()  # Release the authorization read before waiting for artifact I/O.
    with collection_artifact_lock(collection_id):
        document = _save_and_register_upload(db, user_id, collection_id, file)
    background_tasks.add_task(ingestion_service.ingest_document, str(document.id))
    return document


def _save_and_register_upload(db, user_id, collection_id, file):
    # The collection could have been deleted while this upload waited for its
    # artifact lock. Close the read transaction before file I/O.
    try:
        collection_service.get_owned_collection(db, user_id, collection_id)
    except CollectionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    db.rollback()
    file_path = storage_service.save_file(str(user_id), str(collection_id), file)
    try:
        validate_pdf_file(file_path)
    except UploadValidationError as exc:
        # Delete the file we just saved — we don't want orphaned bytes on disk.
        storage_service.delete_file(file_path)
        event("upload_rejected", error_code=exc.error_code.value)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.user_message,
        )

    # The file was validated outside the SQL lock. Recheck admission before the
    # document insert so it cannot commit after the parent is marked deleted.
    try:
        collection_service.lock_owned_active_collection(db, user_id, collection_id)
    except CollectionNotFoundError:
        db.rollback()
        try:
            storage_service.delete_file(file_path)
        except OSError:
            event("upload_unregistered_cleanup_failed")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")

    return document_repository.create(
        db, collection_id=collection_id, filename=file.filename, file_path=file_path
    )


@router.get("/collections/{collection_id}/documents", response_model=list[DocumentResponse])
def list_documents(
    collection_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        collection_service.get_owned_collection(db, current_user.id, collection_id)
    except CollectionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")

    return document_repository.list_by_collection(db, collection_id)


def _get_owned_document(db: Session, user_id: uuid.UUID, document_id: uuid.UUID):
    """Shared ownership check: a document is "owned" if its collection is."""
    document = document_repository.get_by_id(db, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    try:
        collection_service.get_owned_collection(db, user_id, document.collection_id)
    except CollectionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return document


@router.get("/documents/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The frontend polls this to check upload/ingestion status."""
    return _get_owned_document(db, current_user.id, document_id)


class OpenPdfResponse(StreamingResponse):
    """Stream from the already authorized handle and release it on disconnect."""

    def __init__(self, handle, length: int, filename: str):
        self.handle = handle
        filename = filename.replace("\\", "/").rsplit("/", 1)[-1] or "document.pdf"
        super().__init__(iter(lambda: handle.read(64 * 1024), b""), media_type="application/pdf", headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f"inline; filename=\"document.pdf\"; filename*=UTF-8''{quote(filename, safe='')}",
            "Content-Length": str(length),
            "X-Content-Type-Options": "nosniff",
        })

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.handle.close()


@router.get("/documents/{document_id}/content", response_class=StreamingResponse,
            responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}})
def get_document_content(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.id
    collection_id = _get_owned_document(db, user_id, document_id).collection_id
    db.rollback()
    handle = None
    try:
        with collection_artifact_lock(collection_id):
            collection_service.lock_owned_active_collection(db, user_id, collection_id)
            document = document_repository.lock_by_id(db, document_id, collection_id)
            if document is None or document.delete_requested_at is not None or document.status != DocumentStatus.ready:
                raise HTTPException(status_code=404, detail="Document not found")
            handle, length = storage_service.open_document_pdf(user_id, collection_id, document.file_path)
            if not 0 < length <= settings.max_upload_size_bytes:
                raise HTTPException(status_code=404, detail="Document not found")
            filename = document.filename
        db.rollback()  # Release database locks before sending bytes to the client.
        response = OpenPdfResponse(handle, length, filename)
        handle = None  # The response owns the descriptor once constructed.
        return response
    except (CollectionNotFoundError, UnsafeUploadPath, OSError):
        raise HTTPException(status_code=404, detail="Document not found") from None
    finally:
        if handle is not None:
            handle.close()


@router.delete("/documents/{document_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_document(
    document_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        deletion_service.request_deletion(db, current_user.id, document_id=document_id)
    except deletion_service.DeletionTargetNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return {"status": "cleanup_pending"}

