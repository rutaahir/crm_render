"""Shared FlyOCI email branding: live site URLs and HTML shell with logo."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from html import escape

from django.conf import settings
from django.utils import timezone

LIVE_SITE_URL = "https://flyoci.com"

_LOCALHOST_PREFIXES = (
    "http://localhost:3000",
    "https://localhost:3000",
    "http://127.0.0.1:3000",
    "https://127.0.0.1:3000",
)


def get_frontend_base_url() -> str:
    """Public site base URL for links in emails (never localhost in production emails)."""
    raw = (
        getattr(settings, "FRONTEND_BASE_URL", "")
        or getattr(settings, "SITE_URL", "")
        or ""
    ).strip().rstrip("/")
    if not raw:
        return LIVE_SITE_URL
    lowered = raw.lower()
    if "localhost" in lowered or "127.0.0.1" in lowered:
        return LIVE_SITE_URL
    return raw


def get_logo_url() -> str:
    return f"{get_frontend_base_url()}/logo.png"


def format_email_money(amount, *, currency: str = "GBP") -> str:
    """Format a major-unit amount for customer emails, e.g. £78.00."""
    try:
        value = Decimal(str(amount or 0)).quantize(Decimal("0.01"))
    except Exception:
        value = Decimal("0.00")
    code = (currency or "GBP").strip().upper()
    if code == "GBP":
        return f"£{value:.2f}"
    return f"{code} {value:.2f}"


def format_email_datetime(when: datetime | None = None) -> str:
    """Human-readable local datetime for emails, e.g. 28 Jul 2026, 11:20 AM."""
    moment = when or timezone.now()
    if timezone.is_aware(moment):
        moment = timezone.localtime(moment)
    hour_12 = moment.strftime("%I").lstrip("0") or "0"
    ampm = moment.strftime("%p")
    return f"{moment.strftime('%d %b %Y')}, {hour_12}:{moment.strftime('%M')} {ampm}"


def normalize_email_url(url: str) -> str:
    if not url:
        return url
    normalized = url.strip()
    base = get_frontend_base_url()
    for prefix in _LOCALHOST_PREFIXES:
        normalized = normalized.replace(prefix, base)
    return normalized


def normalize_email_html(html: str) -> str:
    if not html:
        return html
    normalized = html
    base = get_frontend_base_url()
    for prefix in _LOCALHOST_PREFIXES:
        normalized = normalized.replace(prefix, base)
    return normalized


def render_email_html(
    title: str,
    body_html: str,
    cta_label: str = "",
    cta_url: str = "",
    *,
    footer_tagline: str = "Independent Private Visa Service",
) -> str:
    """Standard HTML email wrapper for customer, staff, admin, and ops manager messages."""
    safe_title = escape(title)
    body_html = normalize_email_html(body_html)
    cta_url = normalize_email_url(cta_url)
    logo_url = escape(get_logo_url())
    site_url = escape(get_frontend_base_url())
    safe_footer = escape(footer_tagline)
    try:
        from core.mail_credentials import resolve_support_email

        support_email = resolve_support_email()
    except Exception:
        support_email = "support@flyoci.com"
    safe_support = escape(support_email)

    cta_block = ""
    if cta_label and cta_url:
        safe_cta_label = escape(cta_label)
        safe_cta_url = escape(cta_url)
        cta_block = f"""
        <div style="text-align:center;margin:32px 0;">
          <a href="{safe_cta_url}" style="background:#1c69dd;color:#ffffff;text-decoration:none;padding:14px 32px;border-radius:10px;font-size:15px;font-weight:700;display:inline-block;">{safe_cta_label}</a>
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1.0"/>
<title>{safe_title}</title></head>
<body style="margin:0;padding:0;background:#f0f4f8;font-family:Arial,Helvetica,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#f0f4f8;padding:40px 16px;">
    <tr><td align="center">
      <table width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#ffffff;border-radius:14px;overflow:hidden;box-shadow:0 4px 24px rgba(0,0,0,0.08);">
        <tr>
          <td style="background:linear-gradient(135deg,#041020 0%,#1c69dd 100%);padding:28px 40px;text-align:center;">
            <a href="{site_url}" style="text-decoration:none;display:inline-block;">
              <img src="{logo_url}" alt="FlyOCI" width="160" height="48" style="height:48px;width:auto;max-width:180px;display:block;margin:0 auto;border:0;outline:none;" />
            </a>
          </td>
        </tr>
        <tr>
          <td style="background:#eef4ff;padding:20px 40px;border-bottom:1px solid #dde8f5;">
            <h1 style="margin:0;font-size:20px;font-weight:700;color:#041020;">{safe_title}</h1>
          </td>
        </tr>
        <tr>
          <td style="padding:32px 40px;color:#334e68;font-size:15px;line-height:1.7;">
            {body_html}
            {cta_block}
          </td>
        </tr>
        <tr>
          <td style="padding:0 40px;"><hr style="border:none;border-top:1px solid #e5edf7;margin:0;"/></td>
        </tr>
        <tr>
          <td style="padding:24px 40px;background:#f8fafd;text-align:center;">
            <p style="margin:0 0 6px;font-size:13px;color:#486581;font-weight:600;">FlyOCI · {safe_footer}</p>
            <p style="margin:0 0 6px;font-size:12px;color:#627d98;">Not affiliated with any government authority.</p>
            <p style="margin:0;font-size:12px;color:#627d98;">
              <a href="mailto:{safe_support}" style="color:#1c69dd;text-decoration:none;">{safe_support}</a>
              &nbsp;·&nbsp;
              <a href="{site_url}" style="color:#1c69dd;text-decoration:none;">flyoci.com</a>
            </p>
          </td>
        </tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""
