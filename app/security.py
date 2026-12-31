# app/security.py
# Security middleware: authentication, rate limiting, input validation
import logging
import re
import time
from collections import defaultdict
from typing import Callable, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from app.config import settings

logger = logging.getLogger(__name__)

# Rate limiter
limiter = Limiter(key_func=get_remote_address)

# API Key header for authentication
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


class SecurityConfig(BaseModel):
    """Security configuration."""
    enabled: bool = True
    api_keys: list[str] = []
    rate_limit_requests: int = 100
    rate_limit_window: int = 60  # seconds
    cors_origins: list[str] = ["*"]
    max_request_size: int = 10 * 1024 * 1024  # 10MB


# In-memory rate limit store (use Redis in production)
_rate_limit_store: dict[str, list[float]] = defaultdict(list)


def get_security_config() -> SecurityConfig:
    """Get security configuration from settings."""
    return SecurityConfig(
        enabled=settings.is_production or settings.environment == "staging",
        api_keys=settings.api_keys,
        rate_limit_requests=settings.rate_limit_requests,
        rate_limit_window=settings.rate_limit_window,
    )


async def verify_api_key(
    request: Request,
    api_key: Optional[str] = Depends(api_key_header),
    config: SecurityConfig = Depends(get_security_config),
) -> Optional[str]:
    """
    Verify API key authentication.

    In local development, authentication is optional.
    In production/staging, valid API key is required.
    """
    if not config.enabled:
        return None

    # Allow health check without auth
    if request.url.path in ["/health", "/", "/docs", "/openapi.json", "/redoc"]:
        return None

    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key required",
            headers={"WWW-Authenticate": "ApiKey"},
        )

    if api_key not in config.api_keys:
        logger.warning(f"Invalid API key attempt from {get_remote_address(request)}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "ApiKey"},
        )

    return api_key


def check_rate_limit(
    request: Request,
    config: SecurityConfig = Depends(get_security_config),
) -> None:
    """
    Check rate limit for the request.

    Uses in-memory store (replace with Redis in production).
    """
    if not config.enabled:
        return

    client_ip = get_remote_address(request)
    now = time.time()
    window_start = now - config.rate_limit_window

    # Clean old entries
    _rate_limit_store[client_ip] = [
        ts for ts in _rate_limit_store[client_ip] if ts > window_start
    ]

    if len(_rate_limit_store[client_ip]) >= config.rate_limit_requests:
        logger.warning(f"Rate limit exceeded for {client_ip}")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Max {config.rate_limit_requests} requests per {config.rate_limit_window}s",
        )

    _rate_limit_store[client_ip].append(now)


# Input sanitization patterns
PROMPT_INJECTION_PATTERNS = [
    r"(?i)ignore\s+(previous|above|all)\s+instructions",
    r"(?i)system\s*:\s*you\s+are",
    r"(?i)as\s+an\s+ai\s+(language\s+)?model",
    r"(?i)disregard\s+(the\s+)?(previous|above)",
    r"(?i)forget\s+(everything|all\s+instructions)",
    r"(?i)new\s+instructions?\s*:",
    r"(?i)override\s+(system|default)\s+(prompt|instructions)",
    r"(?i)pretend\s+to\s+be",
    r"(?i)act\s+as\s+(if\s+)?(you\s+are\s+)?",
    r"(?i)roleplay\s+as",
    r"(?i)simulate\s+(a\s+)?",
    r"<\s*system\s*>",
    r"<\s*/\s*system\s*>",
    r"```\s*system",
    r"###\s*system",
]

SQL_INJECTION_PATTERNS = [
    r"(?i)(\bunion\b|\bselect\b|\binsert\b|\bupdate\b|\bdelete\b|\bdrop\b|\bcreate\b|\balter\b)\s+.*\bfrom\b",
    r"(?i)\bor\b\s+['\"]?\s*['\"]?\s*=\s*['\"]?\s*['\"]?",
    r"(?i);\s*--",
    r"(?i)'\s*;\s*--",
    r"(?i)exec\s*\(",
    r"(?i)xp_cmdshell",
]

XSS_PATTERNS = [
    r"<script[^>]*>.*?</script>",
    r"javascript:",
    r"on\w+\s*=",
    r"<iframe[^>]*>",
    r"<object[^>]*>",
    r"<embed[^>]*>",
]


def sanitize_input(text: str, max_length: int = 10000) -> str:
    """
    Sanitize user input to prevent injection attacks.

    Args:
        text: Input text to sanitize
        max_length: Maximum allowed length

    Returns:
        Sanitized text

    Raises:
        ValueError: If malicious patterns detected
    """
    if not text:
        return ""

    # Length check
    if len(text) > max_length:
        raise ValueError(f"Input exceeds maximum length of {max_length} characters")

    # Check for prompt injection
    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, text):
            logger.warning(f"Prompt injection attempt detected: {pattern}")
            raise ValueError("Potentially malicious input detected")

    # Check for SQL injection
    for pattern in SQL_INJECTION_PATTERNS:
        if re.search(pattern, text):
            logger.warning(f"SQL injection attempt detected: {pattern}")
            raise ValueError("Potentially malicious input detected")

    # Check for XSS
    for pattern in XSS_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            logger.warning(f"XSS attempt detected: {pattern}")
            raise ValueError("Potentially malicious input detected")

    # Basic HTML escape for safety
    text = (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )

    return text


def sanitize_ticket_content(name: str, description: str) -> tuple[str, str]:
    """
    Sanitize ticket name and description.

    Ticket content comes from Odoo (trusted) but could contain
    user-submitted data that might have injection attempts.
    """
    safe_name = sanitize_input(name, max_length=500)
    safe_description = sanitize_input(description, max_length=50000)
    return safe_name, safe_description


def setup_security(app: FastAPI) -> None:
    """Configure security middleware for the FastAPI app."""
    config = get_security_config()

    # Rate limiting
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # CORS - restrict in production
    if config.enabled:
        from fastapi.middleware.cors import CORSMiddleware
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_origins if config.cors_origins != ["*"] else ["*"],
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["*"],
            expose_headers=["X-Request-ID"],
        )
    else:
        # Local development - permissive CORS
        from fastapi.middleware.cors import CORSMiddleware
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # Request size limit
    @app.middleware("http")
    async def limit_request_size(request: Request, call_next: Callable):
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > config.max_request_size:
            return Response(
                content="Request body too large",
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )
        return await call_next(request)

    # Security headers
    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: Callable):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if config.enabled:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    # Request logging with correlation ID
    @app.middleware("http")
    async def log_requests(request: Request, call_next: Callable):
        import uuid
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4())[:8])
        start_time = time.time()

        logger.info(f"[{request_id}] {request.method} {request.url.path} - Started")

        response = await call_next(request)

        duration = time.time() - start_time
        logger.info(
            f"[{request_id}] {request.method} {request.url.path} - "
            f"Status: {response.status_code} - Duration: {duration:.3f}s"
        )
        response.headers["X-Request-ID"] = request_id
        return response