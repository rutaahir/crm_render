"""Controlled public media serving — files only, never directory listings."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, JsonResponse
from django.views import View

from core.security import PUBLIC_MEDIA_PREFIXES


class PublicMediaFileView(View):
    """
    Serve a single public media file under allowed prefixes.
    - No directory listing
    - No encrypted / private document trees
    - Path traversal rejected
    """

    def get(self, request, relative_path: str = ""):
        raw = (relative_path or "").replace("\\", "/").lstrip("/")
        if not raw or raw.endswith("/") or ".." in raw or raw.startswith("/"):
            return JsonResponse({"error": "Not found."}, status=404)

        allowed = any(raw.startswith(prefix) for prefix in PUBLIC_MEDIA_PREFIXES)
        if not allowed:
            return JsonResponse({"error": "Not found."}, status=404)

        root = Path(settings.MEDIA_ROOT).resolve()
        candidate = (root / raw).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return JsonResponse({"error": "Not found."}, status=404)

        if not candidate.is_file():
            # Never list directories — treat dirs as missing
            return JsonResponse({"error": "Not found."}, status=404)

        content_type, _ = mimetypes.guess_type(str(candidate))
        response = FileResponse(candidate.open("rb"), content_type=content_type or "application/octet-stream")
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "public, max-age=86400"
        response["Content-Disposition"] = f'inline; filename="{candidate.name}"'
        return response


def deny_root(request):
    return JsonResponse({"error": "Not found."}, status=404)
