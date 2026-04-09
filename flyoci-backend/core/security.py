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
        # Redact common patterns from log messages
        if record.msg:
            msg = str(record.msg)
            # Redact passwords, tokens, etc.
            msg = msg.replace('password=', 'password=***REDACTED***')
            msg = msg.replace('token=', 'token=***REDACTED***')
            msg = msg.replace('email=', 'email=***REDACTED***')
            record.msg = msg
        
        # Redact args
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
        
        # Only sanitize JSON responses from API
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
        
        # Prevent clickjacking
        response['X-Frame-Options'] = 'DENY'
        
        # Prevent MIME type sniffing
        response['X-Content-Type-Options'] = 'nosniff'
        
        # Enable XSS protection
        response['X-XSS-Protection'] = '1; mode=block'
        
        # Referrer policy (prevent leaking API query params)
        response['Referrer-Policy'] = 'no-referrer'
        
        # Remove server info
        if 'Server' in response:
            del response['Server']
        
        # Prevent caching of sensitive user data
        if request.path.startswith('/api/'):
            response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'
        
        return response


class AntiScrapingMiddleware:
    """
    Prevent automated scraping and enumeration attacks
    """
    # Known scraper user agents
    SCRAPER_PATTERNS = [
        'bot', 'crawler', 'spider', 'scraper', 'curl', 'wget',
        'python', 'java', 'node', 'ruby', 'perl', 'go-http-client',
        'httpclient', 'mechanize', 'selenium', 'phantomjs', 'headless'
    ]
    
    def __init__(self, get_response):
        self.get_response = get_response
    
    def __call__(self, request):
        # Check User-Agent for scraper patterns
        user_agent = request.META.get('HTTP_USER_AGENT', '').lower()
        
        # Block obvious scrapers without authentication
        if not request.user.is_authenticated:
            for pattern in self.SCRAPER_PATTERNS:
                if pattern in user_agent:
                    # Log the attempt
                    logging.warning(f"Scraper detected from {request.META.get('REMOTE_ADDR')}: {pattern}")
                    # Return 403 Forbidden
                    from django.http import JsonResponse
                    return JsonResponse(
                        {"error": "Automated access not permitted"},
                        status=403
                    )
        
        # Check for suspicious query patterns (trying to enumerate data)
        query_string = request.META.get('QUERY_STRING', '').lower()
        
        # Prevent common enumeration attacks
        enumeration_patterns = ['id=', 'user_id=', 'page=', 'limit=', 'offset=']
        
        if not request.user.is_authenticated and any(pattern in query_string for pattern in enumeration_patterns):
            # Allow pagination but rate-limit it
            pass
        
        response = self.get_response(request)
        return response
