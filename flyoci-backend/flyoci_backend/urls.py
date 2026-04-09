"""
URL configuration for flyoci_backend project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path
from django.http import HttpResponse

def robots_txt(request):
    """Serve robots.txt to prevent indexing and scraping"""
    content = """User-agent: *
Disallow: /api/
Disallow: /admin/
Disallow: /media/
Disallow: /uploads/

User-agent: AhrefsBot
Disallow: /

User-agent: SemrushBot
Disallow: /

Crawl-delay: 10
"""
    return HttpResponse(content, content_type="text/plain")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("core.urls")),
    path("robots.txt", robots_txt),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
