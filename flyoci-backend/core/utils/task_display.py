"""Human-readable task description helpers for staff UI / emails."""

from __future__ import annotations

import re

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
