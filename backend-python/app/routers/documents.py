"""Document uploads against an application — secure handling of taxpayer files.

Port of the original Next.js documents route:
  * authorization: owner, ADMIN, or STAFF assigned to the application
  * validation by MAGIC BYTES (not the client MIME/extension): PDF/JPEG/PNG/WebP,
    or a real DOCX/XLSX (ZIP containing [Content_Types].xml)
  * size limit enforced before and after reading
  * server-generated safe storage key; only the key is kept in the DB
  * orphaned object is deleted on any DB failure
  * download is streamed only to authorized users
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Application, Document, StatusEvent, User
from ..security.deps import can_access_application, require_user
from ..storage import (
    ALLOWED_MIME, MAX_UPLOAD_BYTES, OFFICE_ZIP_MIME, build_key, delete_object,
    get_object, looks_like_office_openxml, put_object, sniff_mime,
)

log = logging.getLogger("documents")
router = APIRouter(prefix="/api/applications", tags=["documents"])


def _load_authorized(ref: str, user: User, db: Session) -> Application:
    app = db.scalar(select(Application).where(Application.reference == ref))
    if not app or not can_access_application(user, app):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return app


@router.get("/{ref}/documents")
def list_documents(ref: str, user: User = Depends(require_user), db: Session = Depends(get_db)):
    app = _load_authorized(ref, user, db)
    rows = db.scalars(
        select(Document).where(Document.application_id == app.id).order_by(Document.uploaded_at.desc())
    ).all()
    return {"documents": [{
        "id": d.id, "label": d.label, "fileName": d.file_name,
        "mimeType": d.mime_type, "sizeBytes": d.size_bytes,
        "uploadedAt": d.uploaded_at.isoformat(),
    } for d in rows]}


@router.post("/{ref}/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(ref: str, file: UploadFile = File(...), label: str | None = None,
                          user: User = Depends(require_user), db: Session = Depends(get_db)):
    app = _load_authorized(ref, user, db)

    content_type = file.content_type or "application/octet-stream"
    if content_type not in ALLOWED_MIME:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            "Unsupported file type. Upload a PDF, image (JPG/PNG/WebP), or DOCX/XLSX.")

    buf = await file.read()
    if len(buf) == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The file is empty.")
    if len(buf) > MAX_UPLOAD_BYTES:
        mb = MAX_UPLOAD_BYTES // 1024 // 1024
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"File too large. Maximum is {mb} MB.")

    # Verify the REAL type by magic bytes, not the client MIME/extension.
    sniffed = sniff_mime(buf)
    if sniffed:
        stored_type = sniffed
    elif content_type in OFFICE_ZIP_MIME and looks_like_office_openxml(buf):
        stored_type = content_type
    else:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            "The file content did not match an allowed type (PDF, image, or DOCX/XLSX).")

    name = file.filename or "document"
    key = build_key(app.id, name)
    driver = put_object(key, buf, stored_type)["driver"]
    try:
        db.add(Document(
            application_id=app.id, label=(label or name)[:200], file_name=name[:200],
            storage_key=key, storage_driver=driver, mime_type=stored_type,
            size_bytes=len(buf), uploaded_by_id=user.id,
        ))
        if app.status == "DOCUMENTS_REQUIRED":
            app.status = "UNDER_REVIEW"
            db.add(StatusEvent(application_id=app.id, status="UNDER_REVIEW",
                               note="Documents provided by customer."))
        db.commit()
    except Exception:
        db.rollback()
        try:
            delete_object(key, driver)
        except Exception as err:  # noqa: BLE001
            log.error("cleanup after DB failure failed: %s", err)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not save the document. Please try again.")
    return {"ok": True}


@router.get("/{ref}/documents/{doc_id}")
def download_document(ref: str, doc_id: str, user: User = Depends(require_user), db: Session = Depends(get_db)):
    app = _load_authorized(ref, user, db)
    doc = db.get(Document, doc_id)
    if not doc or doc.application_id != app.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    obj = get_object(doc.storage_key, doc.storage_driver or "local")
    return Response(
        content=obj.body,
        media_type=doc.mime_type or obj.content_type,
        headers={"Content-Disposition": f'inline; filename="{doc.file_name}"'},
    )
