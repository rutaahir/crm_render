"""Parse airline e-ticket / itinerary PDFs into EasyFly booking fields."""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any

MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

TITLE_RE = re.compile(r"^(?:Mr|Mrs|Ms|Miss|Mstr|Master|Dr)\.?\s+", re.IGNORECASE)
PNR_PATTERNS = [
    re.compile(r"PNR(?:/Booking\s*Reference)?\s*([A-Z0-9]{5,8})\b", re.IGNORECASE),
    re.compile(r"Booking\s*Reference[:\s]+([A-Z0-9]{5,8})\b", re.IGNORECASE),
    re.compile(r"\bPNR[:\s]+([A-Z0-9]{5,8})\b", re.IGNORECASE),
]
AIRLINE_FROM_FLIGHT = re.compile(r"\b([A-Z0-9]{2})\s*\d{1,4}\s*\([A-Z0-9]+\)")
AIRLINE_CODE_HINTS = {
    "indigo": "6E",
    "goindigo": "6E",
    "air india": "AI",
    "vistara": "UK",
    "spicejet": "SG",
    "akasa": "QP",
    "emirates": "EK",
    "qatar": "QR",
    "british airways": "BA",
}
DATE_PATTERNS = [
    re.compile(
        r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{4})",
        re.IGNORECASE,
    ),
    re.compile(
        r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{1,2}),?\s+(\d{4})",
        re.IGNORECASE,
    ),
]
PASSENGER_LINE_RE = re.compile(
    r"(?:Mr|Mrs|Ms|Miss|Mstr|Master|Dr)\.?\s+([A-Z][A-Z\s\.']+?)\s+(Adult|Child|Infant|Youth)\s*\|",
    re.IGNORECASE,
)
SECTOR_RE = re.compile(r"\b([A-Z]{3})-([A-Z]{3})\b")


def _pdf_to_text(file_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("pypdf is required to extract ticket PDFs.") from exc

    reader = PdfReader(io.BytesIO(file_bytes))
    chunks: list[str] = []
    for page in reader.pages:
        chunks.append(page.extract_text() or "")
    return "\n".join(chunks)


def _normalize_spaces(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.replace("\r", "\n")).strip()


def _parse_date_token(day: str, month: str, year: str) -> str | None:
    month_num = MONTHS.get(month[:3].lower())
    if not month_num:
        return None
    try:
        return datetime(int(year), month_num, int(day)).date().isoformat()
    except ValueError:
        return None


def _extract_dates(text: str) -> list[str]:
    found: list[str] = []
    for match in DATE_PATTERNS[0].finditer(text):
        parsed = _parse_date_token(match.group(1), match.group(2), match.group(3))
        if parsed and parsed not in found:
            found.append(parsed)
    for match in DATE_PATTERNS[1].finditer(text):
        parsed = _parse_date_token(match.group(2), match.group(1), match.group(3))
        if parsed and parsed not in found:
            found.append(parsed)
    return found


def _split_name(full_name: str) -> tuple[str, str]:
    cleaned = TITLE_RE.sub("", _normalize_spaces(full_name)).strip(" ,")
    parts = [p for p in cleaned.split() if p]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0].title(), ""
    return " ".join(parts[:-1]).title(), parts[-1].title()


def _map_passenger_type(raw: str) -> str:
    key = (raw or "").strip().lower()
    if key in {"child", "infant", "youth", "adult"}:
        return key
    return "adult"


def _extract_pnr(text: str) -> str:
    for pattern in PNR_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1).upper()
    return ""


def _extract_airline(text: str) -> str:
    lower = text.lower()
    for hint, code in AIRLINE_CODE_HINTS.items():
        if hint in lower:
            return code
    match = AIRLINE_FROM_FLIGHT.search(text)
    if match:
        return match.group(1).upper()
    return ""


def _extract_passengers(text: str) -> list[dict[str, str]]:
    passengers: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in PASSENGER_LINE_RE.finditer(text):
        full = _normalize_spaces(match.group(1))
        ptype = _map_passenger_type(match.group(2))
        first, last = _split_name(full)
        key = f"{first}|{last}".lower()
        if not first or key in seen:
            continue
        seen.add(key)
        passengers.append(
            {
                "first_name": first,
                "last_name": last,
                "full_name": f"{first} {last}".strip(),
                "passenger_type": ptype,
            }
        )
    return passengers


def _extract_route(text: str) -> tuple[str, str, str]:
    sectors = SECTOR_RE.findall(text)
    if not sectors:
        return "", "", ""
    # Prefer the overall origin→final destination when multi-sector.
    origins = [a for a, _ in sectors]
    dests = [b for _, b in sectors]
    from_code = (origins[0] if origins else "").upper()
    to_code = (dests[-1] if dests else "").upper()
    route = f"{from_code}-{to_code}" if from_code and to_code else ""
    return from_code, to_code, route


def _extract_dep_and_return(text: str, dates: list[str]) -> tuple[str, str]:
    """
    Prefer travel dates near flight lines; fall back to chronological unique dates
    excluding booking-date-only noise when possible.
    """
    booking_date = None
    booking_match = re.search(
        r"Date of booking\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})",
        text,
        re.IGNORECASE,
    )
    if booking_match:
        for pattern in DATE_PATTERNS:
            m = pattern.search(booking_match.group(1))
            if m and pattern is DATE_PATTERNS[0]:
                booking_date = _parse_date_token(m.group(1), m.group(2), m.group(3))
                break

    travel_dates = [d for d in dates if d != booking_date]
    if not travel_dates:
        travel_dates = list(dates)

    dep = travel_dates[0] if travel_dates else ""
    ret = ""
    # Only treat a later distinct date as return when clearly present.
    later = [d for d in travel_dates if dep and d > dep]
    if later:
        ret = later[-1]
    return dep, ret


def parse_ticket_text(text: str) -> dict[str, Any]:
    normalized = _normalize_spaces(text)
    pnr = _extract_pnr(normalized)
    airline = _extract_airline(normalized)
    passengers = _extract_passengers(normalized)
    dates = _extract_dates(normalized)
    dep_date, return_date = _extract_dep_and_return(normalized, dates)
    from_airport, to_airport, route = _extract_route(normalized)

    pax_name = ""
    if passengers:
        pax_name = passengers[0]["full_name"]
        if len(passengers) > 1:
            pax_name = f"{passengers[0]['full_name']} +{len(passengers) - 1}"

    filled = [pnr, airline, pax_name, dep_date, from_airport, to_airport]
    return {
        "pnr": pnr,
        "airline_code": airline,
        "pax_name": pax_name,
        "dep_date": dep_date,
        "return_date": return_date,
        "from_airport": from_airport,
        "to_airport": to_airport,
        "route": route,
        "passengers": passengers,
        "source": "indigo" if "indigo" in normalized.lower() or airline == "6E" else "generic",
        "fields_found": sum(1 for value in filled if value),
    }


def extract_ticket_from_bytes(file_bytes: bytes, filename: str = "") -> dict[str, Any]:
    name = (filename or "").lower()
    if name.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
        raise ValueError("Image tickets are not supported yet. Please upload a PDF ticket.")

    text = _pdf_to_text(file_bytes)
    if not text.strip():
        raise ValueError("Could not read text from this PDF. It may be a scanned image.")

    parsed = parse_ticket_text(text)
    if parsed["fields_found"] == 0:
        raise ValueError("No booking details found in this ticket PDF.")
    return parsed
