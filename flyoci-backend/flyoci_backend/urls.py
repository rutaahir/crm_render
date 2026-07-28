"""
URL configuration for flyoci_backend project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
"""

from django.contrib import admin
from django.urls import include, path, re_path
from django.http import HttpResponse

from core.media_views import PublicMediaFileView, deny_root


def robots_txt(request):
    """Serve robots.txt to prevent indexing and scraping"""
    content = """User-agent: *
Disallow: /

User-agent: AhrefsBot
Disallow: /

User-agent: SemrushBot
Disallow: /
"""
    return HttpResponse(content, content_type="text/plain")


urlpatterns = [
    path("", deny_root, name="root-deny"),
    path("admin/", admin.site.urls),
    path("api/", include("core.urls")),
    path("robots.txt", robots_txt),
    # Public marketing images only (origin-countries/, blog/). Never lists folders.
    re_path(r"^media/(?P<relative_path>.+)$", PublicMediaFileView.as_view(), name="public-media"),
]

# Never mount django.conf.urls.static — it can expose upload trees in DEBUG.
# Encrypted documents must be fetched only via authenticated document APIs.
