"""Shared helpers for resolving customer/applicant display names and notes merges."""

from __future__ import annotations

import re

_APPLICANT_RE = re.compile(r"Applicant:\s*([^|]+)", flags=re.IGNORECASE)
_NAME_RE = re.compile(r"(?:Full\s*Name|Applicant\s*Name|Name):\s*([^|\n]+)", flags=re.IGNORECASE)
_OPS_NOTE_RE = re.compile(
    r"^(Submitted\.|Decision\s*ref\s*:|Decision recorded\.|Correction requested:|Govt\s*ref\s*:|Progress updated|Escalated by staff|Task completed)",
    flags=re.IGNORECASE,
)


def extract_applicant_from_notes(notes: str | None) -> str:
    text = (notes or "").strip()
    if not text:
        return ""
    match = _APPLICANT_RE.search(text)
    if match:
        return match.group(1).strip()
    match = _NAME_RE.search(text)
    if match:
        return match.group(1).strip()
    return ""


def is_staff_operational_note(text: str | None) -> bool:
    value = (text or "").strip()
    if not value:
        return False
    return bool(_OPS_NOTE_RE.search(value))


def _strip_operational_segments(notes: str) -> str:
    """Remove staff ops markers so customer free-text / Applicant stay intact."""
    parts = [part.strip() for part in (notes or "").split("|")]
    kept: list[str] = []
    for part in parts:
        if not part:
            continue
        if is_staff_operational_note(part):
            continue
        # Multi-line correction dumps
        if part.lower().startswith("correction requested:"):
            continue
        kept.append(part)
    return " | ".join(kept).strip()


def merge_notes_preserving_applicant(existing_notes: str | None, new_notes: str | None) -> str:
    """
    When staff/customer notes overwrite application.notes, keep the Applicant: marker
    so kanban customer names do not fall back to the account owner.

    Staff operational notes (govt ref / decision / correction) are appended and must
    not wipe prior customer free-text.
    """
    existing = (existing_notes or "").strip()
    incoming = (new_notes or "").strip()
    applicant = extract_applicant_from_notes(existing)

    if is_staff_operational_note(incoming):
        preserved = _strip_operational_segments(existing)
        # Ensure Applicant prefix remains if we had one.
        if applicant and not _APPLICANT_RE.search(preserved):
            preserved = f"Applicant: {applicant}" + (f" | {preserved}" if preserved else "")
        if preserved:
            return f"{preserved} | {incoming}" if incoming else preserved
        if applicant:
            return f"Applicant: {applicant} | {incoming}" if incoming else f"Applicant: {applicant}"
        return incoming

    if not applicant:
        return incoming
    if _APPLICANT_RE.search(incoming):
        return incoming
    prefix = f"Applicant: {applicant}"
    return f"{prefix} | {incoming}" if incoming else prefix


def resolve_application_customer_name(application) -> str:
    """Prefer applicant name from application notes, then account name/email."""
    if application is None:
        return ""
    from_notes = extract_applicant_from_notes(getattr(application, "notes", "") or "")
    if from_notes:
        return from_notes
    user = getattr(application, "user", None)
    if user is None:
        return ""
    first_name = (getattr(user, "first_name", "") or "").strip()
    last_name = (getattr(user, "last_name", "") or "").strip()
    full_name = f"{first_name} {last_name}".strip()
    return full_name or getattr(user, "email", "") or f"Customer {getattr(application, 'user_id', '')}"
