"""
Security utilities to prevent sensitive data exposure in logs and responses
"""
import json
import logging
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.decorators import decorator_from_middleware_with_args

# Sensitive field patterns to filter
ALWAYS_REDACT_FIELDS = {
    'password', 'passwd', 'pwd', 'secret',
    'api_key', 'apikey', 'private_key',
    'credit_card', 'cc_number', 'ssn', 'social_security',
    'authorization', 'cookie', 'session_id', 'csrf_token'
}
TOKEN_RELATED_FIELDS = {
    'token', 'tokens', 'refresh', 'access_token', 'refresh_token', 'x-access-token'
}
SENSITIVE_HEADERS = {
    'authorization', 'cookie', 'x-api-key', 'x-auth-token',
    'x-csrf-token', 'x-access-token'
}

def sanitize_dict(data, depth=0, max_depth=5):
    """
    Recursively sanitize dictionary to remove sensitive fields.
    Returns a copy with sensitive data redacted.
    """
    if depth > max_depth or not isinstance(data, (dict, list)):
        return data
    
    if isinstance(data, dict):
        sanitized = {}
        for key, value in data.items():
            key_lower = key.lower()
            redact_tokens = getattr(settings, "REDACT_AUTH_TOKENS_IN_RESPONSES", True)
            if any(sensitive in key_lower for sensitive in ALWAYS_REDACT_FIELDS):
                sanitized[key] = "***REDACTED***"
            elif redact_tokens and any(sensitive in key_lower for sensitive in TOKEN_RELATED_FIELDS):
                sanitized[key] = "***REDACTED***"
            elif isinstance(value, (dict, list)):
                sanitized[key] = sanitize_dict(value, depth + 1, max_depth)
            else:
                sanitized[key] = value
        return sanitized
    
    elif isinstance(data, list):
        return [sanitize_dict(item, depth + 1, max_depth) if isinstance(item, (dict, list)) else item for item in data]
    
    return data


class SensitiveDataFilter(logging.Filter):
    """
    Logging filter to redact sensitive information from log records
    """
    def filter(self, record):
        if record.msg:
            msg = str(record.msg)
            msg = msg.replace('password=', 'password=***REDACTED***')
            msg = msg.replace('token=', 'token=***REDACTED***')
            msg = msg.replace('email=', 'email=***REDACTED***')
            record.msg = msg
        
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: "***REDACTED***" if any(s in k.lower() for s in ALWAYS_REDACT_FIELDS.union(TOKEN_RELATED_FIELDS)) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, (list, tuple)):
                record.args = tuple(
                    "***REDACTED***" if isinstance(arg, str) and any(s in arg.lower() for s in ALWAYS_REDACT_FIELDS.union(TOKEN_RELATED_FIELDS)) else arg
                    for arg in record.args
                )
        
        return True


class SanitizeResponseMiddleware:
    """
    Middleware to strip sensitive data from API responses.
    Ensures passwords and tokens never leak to frontend/logs.
    """
    def __init__(self, get_response):
        self.get_response = get_response
    
    def __call__(self, request):
        response = self.get_response(request)
        
        if 'application/json' in response.get('Content-Type', ''):
            try:
                data = json.loads(response.content.decode('utf-8'))
                sanitized = sanitize_dict(data)
                response.content = json.dumps(sanitized).encode('utf-8')
            except (json.JSONDecodeError, AttributeError):
                pass
        
        return response


class SecurityHeadersMiddleware:
    """
    Add security headers to prevent common attacks
    """
    def __init__(self, get_response):
        self.get_response = get_response
    
    def __call__(self, request):
        response = self.get_response(request)
        
        response['X-Frame-Options'] = 'DENY'
        response['X-Content-Type-Options'] = 'nosniff'
        response['X-XSS-Protection'] = '1; mode=block'
        response['Referrer-Policy'] = 'no-referrer'
        
        if 'Server' in response:
            del response['Server']
        
        if request.path.startswith('/api/'):
            response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'
        
        return response


class BlockedIpMiddleware:
    """Reject requests from IPs on the admin block list."""

    TRUSTED_IPS = {"127.0.0.1", "::1", "localhost"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from core.services.ip_security_service import is_ip_blocked

        forwarded = str(request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
        remote_addr = forwarded or str(request.META.get("REMOTE_ADDR") or "").strip()
        if remote_addr and remote_addr not in self.TRUSTED_IPS and is_ip_blocked(remote_addr):
            from django.http import JsonResponse

            return JsonResponse(
                {"error": "Access denied. Your IP address has been blocked."},
                status=403,
            )
        return self.get_response(request)


class AntiScrapingMiddleware:
    """
    Prevent automated scraping and enumeration attacks.
    Localhost (127.0.0.1 / ::1) is always whitelisted to allow
    Next.js server-side rendering to call the Django API freely.
    """
    SCRAPER_PATTERNS = [
        'bot', 'crawler', 'spider', 'scraper', 'curl', 'wget',
        'python', 'java', 'node', 'ruby', 'perl', 'go-http-client',
        'httpclient', 'mechanize', 'selenium', 'phantomjs', 'headless'
    ]

    # IPs that are always allowed regardless of user-agent
    TRUSTED_IPS = {'127.0.0.1', '::1', 'localhost'}

    def __init__(self, get_response):
        self.get_response = get_response
    
    def __call__(self, request):
        remote_addr = request.META.get('REMOTE_ADDR', '')

        # Always allow localhost (Next.js SSR, curl tests, etc.)
        if remote_addr not in self.TRUSTED_IPS:
            user_agent = request.META.get('HTTP_USER_AGENT', '').lower()

            if not request.user.is_authenticated:
                for pattern in self.SCRAPER_PATTERNS:
                    if pattern in user_agent:
                        logging.warning(
                            f"Scraper detected from {remote_addr}: {pattern}"
                        )
                        from django.http import JsonResponse
                        return JsonResponse(
                            {"error": "Automated access not permitted"},
                            status=403
                        )

        response = self.get_response(request)
        return response

# Public marketing assets only — never encrypted docs / easyfly private files.
PUBLIC_MEDIA_PREFIXES = (
    "origin-countries/",
    "blog/",
)

# Paths that must never be browsed or listed.
BLOCKED_PATH_PREFIXES = (
    "/uploads/",
    "/media/encrypted/",
    "/media/easyfly/",
    "/.git/",
    "/.env",
    "/__pycache__/",
    "/node_modules/",
)


def safe_exception_handler(exc, context):
    """Use DRF handler but never leak filesystem paths or traceback details."""
    from rest_framework.views import exception_handler

    response = exception_handler(exc, context)
    if response is None:
        return None
    if response.status_code >= 500:
        response.data = {"detail": "Server error."}
    return response


class FileAccessGuardMiddleware:
    """
    Block directory listing, path traversal, raw upload trees, and API root discovery.
    Documents are only available via authenticated document APIs — never by browsing folders.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest):
        path = (request.path or "").replace("\\", "/")
        lower = path.lower()

        if ".." in path or "%2e%2e" in lower or "\x00" in path:
            from django.http import JsonResponse

            return JsonResponse({"error": "Not found."}, status=404)

        for prefix in BLOCKED_PATH_PREFIXES:
            if lower.startswith(prefix) or lower == prefix.rstrip("/"):
                from django.http import JsonResponse

                return JsonResponse({"error": "Not found."}, status=404)

        # Never allow media folder browsing (with or without trailing slash).
        if lower in {"/media", "/media/"} or (lower.startswith("/media/") and path.endswith("/")):
            from django.http import JsonResponse

            return JsonResponse({"error": "Not found."}, status=404)

        if lower in {
            "/api",
            "/api/",
            "/api/docs",
            "/api/docs/",
            "/api/schema",
            "/api/schema/",
            "/api/redoc",
            "/api/redoc/",
            "/api/swagger",
            "/api/swagger/",
            "/api/swagger-ui",
            "/api/swagger-ui/",
            "/docs",
            "/docs/",
            "/schema",
            "/schema/",
            "/redoc",
            "/redoc/",
            "/swagger",
            "/swagger/",
        }:
            from django.http import JsonResponse

            return JsonResponse({"error": "Not found."}, status=404)

        response = self.get_response(request)
        # DEBUG technical 404 pages list every URL pattern — never expose that.
        if response.status_code == 404:
            content_type = (response.get("Content-Type") or "").lower()
            if "text/html" in content_type:
                from django.http import JsonResponse

                return JsonResponse({"error": "Not found."}, status=404)
        return response
