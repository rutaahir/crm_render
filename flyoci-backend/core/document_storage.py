"""Helpers for encrypted application document folders on disk."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone

from core.models import Application, Document

logger = logging.getLogger(__name__)


def application_folder_ids(application: Application) -> list[str]:
    """Return unique folder name candidates used under uploads/encrypted/."""
    ids: list[str] = []
    for value in (application.file_number, application.reference_number):
        normalized = (value or "").strip()
        if normalized and normalized not in ids:
            ids.append(normalized)
    return ids


def encrypted_root() -> Path:
    return (Path(settings.MEDIA_ROOT) / "encrypted").resolve()


def safe_encrypted_folder(folder_id: str) -> Path | None:
    """Resolve folder path only if it stays inside uploads/encrypted/."""
    normalized = (folder_id or "").strip()
    if not normalized or "/" in normalized or "\\" in normalized or ".." in normalized:
        return None

    root = encrypted_root()
    candidate = (root / normalized).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def folder_exists(folder_id: str) -> bool:
    path = safe_encrypted_folder(folder_id)
    return bool(path and path.is_dir())


def delete_encrypted_folder(folder_id: str) -> bool:
    path = safe_encrypted_folder(folder_id)
    if not path or not path.exists():
        return False
    shutil.rmtree(path, ignore_errors=False)
    return True


def resolve_application_by_folder_id(application_id: str) -> Application | None:
    needle = (application_id or "").strip()
    if not needle:
        return None
    return (
        Application.objects.select_related("user")
        .filter(Q(file_number__iexact=needle) | Q(reference_number__iexact=needle))
        .first()
    )


def document_display_name(document: Document) -> str:
    for candidate in (
        document.original_filename,
        document.document_name,
        document.stored_filename,
    ):
        value = (candidate or "").strip()
        if value:
            return value
    return (document.document_type or "Document").replace("_", " ").title()


def serialize_document_summary(document: Document) -> dict:
    return {
        "id": document.id,
        "document_type": document.document_type,
        "display_name": document_display_name(document),
        "stored_filename": document.stored_filename or "",
        "uploaded_at": document.upload_date.isoformat() if document.upload_date else None,
    }


def list_applications_with_documents():
    return (
        Application.objects.select_related("user", "service")
        .prefetch_related("documents")
        .annotate(document_count=Count("documents", distinct=True))
        .filter(document_count__gt=0)
        .order_by("-updated_at")
    )


def serialize_application_document_storage(application: Application) -> dict:
    folder_ids = application_folder_ids(application)
    primary_folder_id = folder_ids[0] if folder_ids else ""
    user = application.user
    customer_name = " ".join(
        part for part in [(getattr(user, "first_name", "") or "").strip(), (getattr(user, "last_name", "") or "").strip()] if part
    ).strip()
    if not customer_name:
        customer_name = (getattr(user, "email", "") or "").split("@")[0]

    documents = sorted(
        application.documents.all(),
        key=lambda doc: doc.upload_date or timezone.now(),
        reverse=True,
    )

    return {
        "application_id": primary_folder_id,
        "application_pk": application.id,
        "file_number": application.file_number or "",
        "reference_number": application.reference_number or "",
        "customer_name": customer_name,
        "customer_email": getattr(user, "email", "") or "",
        "service_name": getattr(getattr(application, "service", None), "service_name", "") or "",
        "case_type": application.case_type or "",
        "application_status": application.application_status or "",
        "application_status_label": application.get_application_status_display(),
        "current_stage": application.current_stage or "",
        "current_stage_label": application.get_current_stage_display(),
        "created_at": application.created_at.isoformat() if application.created_at else None,
        "latest_upload_at": documents[0].upload_date.isoformat() if documents and documents[0].upload_date else None,
        "document_count": getattr(application, "document_count", application.documents.count()),
        "documents_deleted": bool(application.documents_deleted),
        "documents_deleted_at": application.documents_deleted_at.isoformat() if application.documents_deleted_at else None,
        "folder_ids": folder_ids,
        "folder_exists": any(folder_exists(folder_id) for folder_id in folder_ids),
        "documents": [serialize_document_summary(doc) for doc in documents],
    }


def purge_application_documents_from_server(application: Application) -> dict:
    deleted_folders: list[str] = []
    for folder_id in application_folder_ids(application):
        if delete_encrypted_folder(folder_id):
            deleted_folders.append(folder_id)

    removed_documents = Document.objects.filter(application=application).count()
    Document.objects.filter(application=application).delete()

    application.documents_deleted = True
    application.documents_deleted_at = timezone.now()
    application.save(update_fields=["documents_deleted", "documents_deleted_at", "updated_at"])

    return {
        "application_id": application_folder_ids(application)[0] if application_folder_ids(application) else "",
        "deleted_folders": deleted_folders,
        "removed_document_records": removed_documents,
        "documents_deleted": True,
        "documents_deleted_at": application.documents_deleted_at.isoformat(),
    }
