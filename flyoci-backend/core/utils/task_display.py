"""Human-readable task description helpers for staff UI / emails."""

from __future__ import annotations

import re
from typing import Any

TASK_TYPE_LABEL_MAP = {
    "audit": "Assessment",
    "document_review": "Document Review",
    "form_filling": "Form Filling",
    "form_review": "Form Review",
    "submission": "Submission",
    "delivery_follow_up": "Delivery Follow-up",
    "other": "Other",
}


def resolve_task_type_label(task: Any) -> str:
    """Return a staff-facing task name, never a generic 'Other' for known auto-tasks."""
    description = str(getattr(task, "description", "") or "").lower()
    if "[auto_task:payment-await-docs:" in description:
        return "Document Upload Pending"
    if "[auto_task:assessment-await-payment:" in description:
        return "Payment pending"
    if "audit-submitted" in description:
        return "Assessment"
    if "[review_task:document-review:" in description:
        return "Document Review"
    if "[auto_task:correction-reminder:" in description:
        return "Correction Follow-up"
    if "[auto_task:correction-escalation:" in description:
        return "Correction Escalation"
    if "[auto_task:payment-processing:" in description:
        return "Form Filling"

    key = str(getattr(task, "task_type", "") or "").strip().lower()
    if key in TASK_TYPE_LABEL_MAP and key != "other":
        return TASK_TYPE_LABEL_MAP[key]
    if key and key != "other":
        return key.replace("_", " ").title()
    notes = str(getattr(task, "completion_notes", "") or "").lower()
    if "document upload" in description or "uploads documents" in notes or "documents received" in notes:
        return "Document Upload Pending"
    return TASK_TYPE_LABEL_MAP.get(key, "Task") if key else "Task"


_INTERNAL_MARKER_RE = re.compile(
    r"\[(?:auto[_.-]?task|review[_.-]?task)[^\]]*\]\s*",
    re.IGNORECASE,
)
_LOOSE_MARKER_RE = re.compile(
    r"\b(?:auto[_.-]?task|review[_.-]?task)[a-z0-9_.:-]*\b",
    re.IGNORECASE,
)
_CASE_PREFIX_RE = re.compile(r"^Case\s+[A-Z0-9-]+:\s*", re.IGNORECASE)
_DEADLINE_SUFFIX_RE = re.compile(r"\s*Deadline:\s*[^.]+(?:\.)?\s*$", re.IGNORECASE)
_ASSIGN_FROM_WORKLOAD_RE = re.compile(
    r"\b(?:Awaiting assignment from Workload|Assign from Workload)[^.]*\.\s*",
    re.IGNORECASE,
)

_READABLE_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bReview within\s+(\d+)\s*h\b", re.IGNORECASE), r"Please review within \1 hours"),
    (re.compile(r"\bSubmit within\s+(\d+)\s*h\b", re.IGNORECASE), r"Please submit within \1 hours"),
    (re.compile(r"\bRe-uploaded documents\b", re.IGNORECASE), "Customer re-uploaded documents"),
    (re.compile(r"\bUploaded documents\b", re.IGNORECASE), "Customer uploaded documents"),
    (re.compile(r"\bAudit submitted\b", re.IGNORECASE), "Audit fee paid — documents ready for review"),
    (re.compile(r"\bForm review required\b", re.IGNORECASE), "Form review needed"),
    (
        re.compile(r"\bSubmit application to government/portal\b", re.IGNORECASE),
        "Submit this application to the government portal",
    ),
]


def format_task_description_for_display(description: str | None) -> str:
    """Strip internal markers and return plain-English summary for staff."""
    text = re.sub(r"\s+", " ", (description or "").strip())
    if not text:
        return ""

    text = _INTERNAL_MARKER_RE.sub("", text).strip()
    text = _LOOSE_MARKER_RE.sub("", text).strip()
    text = _CASE_PREFIX_RE.sub("", text).strip()
    text = _DEADLINE_SUFFIX_RE.sub("", text).strip()
    text = _ASSIGN_FROM_WORKLOAD_RE.sub("", text).strip()

    for pattern, replacement in _READABLE_REPLACEMENTS:
        text = pattern.sub(replacement, text)

    text = re.sub(r"\s+", " ", text).strip(" .")
    if text and not text.endswith((".", "!", "?")):
        text = f"{text}."
    return text
