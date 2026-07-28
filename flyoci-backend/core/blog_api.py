"""Blog CMS — admin CRUD + public list/detail APIs."""

from __future__ import annotations

import re
from datetime import datetime

from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.models import BlogCategory, BlogPost
from core.views import api_error, api_success


def _abs_media(request, field) -> str:
    if not field:
        return ""
    try:
        url = field.url
    except ValueError:
        return ""
    if request:
        return request.build_absolute_uri(url)
    return url


def _image_url(request, image_field, fallback_url: str = "") -> str:
    media = _abs_media(request, image_field)
    if media:
        return media
    return (fallback_url or "").strip()


def category_payload(row: BlogCategory) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "slug": row.slug,
        "description": row.description,
        "display_order": row.display_order,
        "is_active": row.is_active,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def post_payload(row: BlogPost, request=None, *, detail: bool = False) -> dict:
    data = {
        "id": row.id,
        "title": row.title,
        "slug": row.slug,
        "category": category_payload(row.category) if row.category_id else None,
        "category_id": row.category_id,
        "excerpt": row.excerpt,
        "featured_image_url": _image_url(request, row.featured_image, row.featured_image_url),
        "author_name": row.author_name,
        "author_title": row.author_title,
        "author_bio": row.author_bio if detail else "",
        "author_image_url": _image_url(request, row.author_image, row.author_image_url),
        "read_time_minutes": row.read_time_minutes,
        "cta_title": row.cta_title,
        "cta_body": row.cta_body,
        "cta_button_text": row.cta_button_text,
        "cta_button_url": row.cta_button_url,
        "meta_title": row.meta_title,
        "meta_description": row.meta_description,
        "is_published": row.is_published,
        "show_on_homepage": row.show_on_homepage,
        "display_order": row.display_order,
        "published_at": row.published_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if detail:
        data["content"] = row.content
        data["faqs"] = row.faqs if isinstance(row.faqs, list) else []
        data["featured_image_url_raw"] = row.featured_image_url
        data["author_image_url_raw"] = row.author_image_url
    return data


def _unique_slug(base: str, exclude_id: int | None = None) -> str:
    root = slugify(base)[:240] or "post"
    slug = root
    n = 2
    while True:
        qs = BlogPost.objects.filter(slug=slug)
        if exclude_id:
            qs = qs.exclude(id=exclude_id)
        if not qs.exists():
            return slug
        slug = f"{root}-{n}"
        n += 1


def _unique_category_slug(base: str, exclude_id: int | None = None) -> str:
    root = slugify(base)[:120] or "category"
    slug = root
    n = 2
    while True:
        qs = BlogCategory.objects.filter(slug=slug)
        if exclude_id:
            qs = qs.exclude(id=exclude_id)
        if not qs.exists():
            return slug
        slug = f"{root}-{n}"
        n += 1


def _parse_bool(value, default=False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _parse_faqs(raw) -> list:
    if raw is None or raw == "":
        return []
    if isinstance(raw, list):
        out = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            q = str(item.get("question") or "").strip()
            a = str(item.get("answer") or "").strip()
            if q and a:
                out.append({"question": q, "answer": a})
        return out
    if isinstance(raw, str):
        import json

        try:
            return _parse_faqs(json.loads(raw))
        except Exception:
            return []
    return []


def _parse_datetime(raw):
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw
    text = str(raw).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text.replace("+00:00", "Z"), fmt)
            if timezone.is_naive(dt):
                return timezone.make_aware(dt, timezone.get_current_timezone())
            return dt
        except ValueError:
            continue
    return None


def _apply_post_fields(row: BlogPost, data: dict, files, *, creating: bool) -> None:
    if "title" in data or creating:
        title = str(data.get("title") or row.title or "").strip()
        if not title:
            raise ValueError("Title is required.")
        row.title = title

    if "slug" in data:
        slug_raw = str(data.get("slug") or "").strip()
        row.slug = _unique_slug(slug_raw or row.title, exclude_id=row.id if row.id else None)
    elif creating:
        row.slug = _unique_slug(row.title)

    if "category_id" in data:
        cid = data.get("category_id")
        if cid in (None, "", "null"):
            row.category = None
        else:
            cat = BlogCategory.objects.filter(id=int(cid)).first()
            if not cat:
                raise ValueError("Invalid category.")
            row.category = cat

    for field in (
        "excerpt",
        "content",
        "featured_image_url",
        "author_name",
        "author_title",
        "author_bio",
        "author_image_url",
        "cta_title",
        "cta_body",
        "cta_button_text",
        "cta_button_url",
        "meta_title",
        "meta_description",
    ):
        if field in data:
            setattr(row, field, str(data.get(field) or "").strip())

    if creating and not row.content:
        raise ValueError("Content is required.")

    if "read_time_minutes" in data:
        try:
            row.read_time_minutes = max(1, int(data.get("read_time_minutes") or 5))
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid read_time_minutes.") from exc

    if "display_order" in data:
        try:
            row.display_order = max(0, int(data.get("display_order") or 0))
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid display_order.") from exc

    if "faqs" in data:
        row.faqs = _parse_faqs(data.get("faqs"))

    if "is_published" in data:
        row.is_published = _parse_bool(data.get("is_published"), row.is_published)
    if "show_on_homepage" in data:
        row.show_on_homepage = _parse_bool(data.get("show_on_homepage"), row.show_on_homepage)

    if "published_at" in data:
        row.published_at = _parse_datetime(data.get("published_at"))

    if row.is_published and not row.published_at:
        row.published_at = timezone.now()

    if files and files.get("featured_image"):
        row.featured_image = files["featured_image"]
    if files and files.get("author_image"):
        row.author_image = files["author_image"]

    if not row.meta_title:
        row.meta_title = row.title
    if not row.meta_description:
        row.meta_description = (row.excerpt or re.sub(r"<[^>]+>", "", row.content or ""))[:300]


# ── Admin: categories ───────────────────────────────────────────────


class AdminBlogCategoryListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "blog"

    def get(self, request):
        rows = BlogCategory.objects.all().order_by("display_order", "name")
        return api_success("Blog categories fetched.", {"categories": [category_payload(r) for r in rows]})

    def post(self, request):
        data = request.data
        name = str(data.get("name") or "").strip()
        if not name:
            return api_error("Name is required.", http_status=status.HTTP_400_BAD_REQUEST)
        slug = str(data.get("slug") or "").strip() or _unique_category_slug(name)
        slug = _unique_category_slug(slug)
        try:
            order = int(data.get("display_order") or 0)
        except (TypeError, ValueError):
            order = 0
        row = BlogCategory.objects.create(
            name=name,
            slug=slug,
            description=str(data.get("description") or "").strip(),
            display_order=max(0, order),
            is_active=_parse_bool(data.get("is_active"), True),
        )
        return api_success("Blog category created.", {"category": category_payload(row)}, http_status=status.HTTP_201_CREATED)


class AdminBlogCategoryDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "blog"

    def patch(self, request, category_id: int):
        row = BlogCategory.objects.filter(id=category_id).first()
        if not row:
            return api_error("Category not found.", http_status=status.HTTP_404_NOT_FOUND)
        data = request.data
        if "name" in data:
            name = str(data.get("name") or "").strip()
            if not name:
                return api_error("Name is required.", http_status=status.HTTP_400_BAD_REQUEST)
            row.name = name
        if "slug" in data:
            slug = str(data.get("slug") or "").strip()
            row.slug = _unique_category_slug(slug or row.name, exclude_id=row.id)
        if "description" in data:
            row.description = str(data.get("description") or "").strip()
        if "display_order" in data:
            try:
                row.display_order = max(0, int(data.get("display_order") or 0))
            except (TypeError, ValueError):
                return api_error("Invalid display_order.", http_status=status.HTTP_400_BAD_REQUEST)
        if "is_active" in data:
            row.is_active = _parse_bool(data.get("is_active"), row.is_active)
        row.save()
        return api_success("Blog category updated.", {"category": category_payload(row)})

    def delete(self, request, category_id: int):
        row = BlogCategory.objects.filter(id=category_id).first()
        if not row:
            return api_error("Category not found.", http_status=status.HTTP_404_NOT_FOUND)
        row.delete()
        return api_success("Blog category deleted.", {"deleted": True})


# ── Admin: posts ────────────────────────────────────────────────────


class AdminBlogPostListCreateAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "blog"
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get(self, request):
        qs = BlogPost.objects.select_related("category").all()
        search = str(request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(Q(title__icontains=search) | Q(slug__icontains=search) | Q(excerpt__icontains=search))
        published = request.query_params.get("published")
        if published in ("true", "false"):
            qs = qs.filter(is_published=published == "true")
        homepage = request.query_params.get("homepage")
        if homepage in ("true", "false"):
            qs = qs.filter(show_on_homepage=homepage == "true")
        category = request.query_params.get("category")
        if category:
            if str(category).isdigit():
                qs = qs.filter(category_id=int(category))
            else:
                qs = qs.filter(category__slug=str(category))
        rows = qs.order_by("-published_at", "-created_at")
        return api_success(
            "Blog posts fetched.",
            {"posts": [post_payload(r, request, detail=False) for r in rows]},
        )

    def post(self, request):
        row = BlogPost()
        try:
            _apply_post_fields(row, request.data, request.FILES, creating=True)
        except ValueError as exc:
            return api_error(str(exc), http_status=status.HTTP_400_BAD_REQUEST)
        row.save()
        return api_success(
            "Blog post created.",
            {"post": post_payload(row, request, detail=True)},
            http_status=status.HTTP_201_CREATED,
        )


class AdminBlogPostDetailAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "blog"
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get(self, request, post_id: int):
        row = BlogPost.objects.select_related("category").filter(id=post_id).first()
        if not row:
            return api_error("Post not found.", http_status=status.HTTP_404_NOT_FOUND)
        return api_success("Blog post fetched.", {"post": post_payload(row, request, detail=True)})

    def patch(self, request, post_id: int):
        row = BlogPost.objects.select_related("category").filter(id=post_id).first()
        if not row:
            return api_error("Post not found.", http_status=status.HTTP_404_NOT_FOUND)
        try:
            _apply_post_fields(row, request.data, request.FILES, creating=False)
        except ValueError as exc:
            return api_error(str(exc), http_status=status.HTTP_400_BAD_REQUEST)
        row.save()
        return api_success("Blog post updated.", {"post": post_payload(row, request, detail=True)})

    def delete(self, request, post_id: int):
        row = BlogPost.objects.filter(id=post_id).first()
        if not row:
            return api_error("Post not found.", http_status=status.HTTP_404_NOT_FOUND)
        row.delete()
        return api_success("Blog post deleted.", {"deleted": True})


# ── Public ──────────────────────────────────────────────────────────


class PublicBlogListAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        qs = BlogPost.objects.select_related("category").filter(is_published=True)
        homepage = request.query_params.get("homepage")
        if homepage == "true":
            qs = qs.filter(show_on_homepage=True).order_by("display_order", "-published_at")
        else:
            qs = qs.order_by("-published_at", "-created_at")
        category = request.query_params.get("category")
        if category:
            qs = qs.filter(category__slug=str(category))
        limit = request.query_params.get("limit")
        if limit and str(limit).isdigit():
            qs = qs[: max(1, min(50, int(limit)))]
        cats = BlogCategory.objects.filter(is_active=True).order_by("display_order", "name")
        return api_success(
            "Blog posts fetched.",
            {
                "posts": [post_payload(r, request, detail=False) for r in qs],
                "categories": [category_payload(c) for c in cats],
            },
        )


class PublicBlogDetailAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, slug: str):
        row = (
            BlogPost.objects.select_related("category")
            .filter(slug=slug, is_published=True)
            .first()
        )
        if not row:
            return api_error("Post not found.", http_status=status.HTTP_404_NOT_FOUND)
        related = (
            BlogPost.objects.select_related("category")
            .filter(is_published=True)
            .exclude(id=row.id)
        )
        if row.category_id:
            related = related.filter(category_id=row.category_id)
        related = related.order_by("-published_at")[:5]
        return api_success(
            "Blog post fetched.",
            {
                "post": post_payload(row, request, detail=True),
                "related": [post_payload(r, request, detail=False) for r in related],
            },
        )
