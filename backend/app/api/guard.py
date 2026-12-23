"""Checks every request before it reaches the app.

1. Only local host names are served (stops DNS rebinding).
2. Other websites cannot change anything: browsers let any page send simple POSTs to
   localhost, and CORS only stops that page from reading the answer.
3. Once a password is set, nothing but the lock screen works without a session.
"""

from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.requests import cookie_parser
from starlette.responses import JSONResponse

from app.config import settings
from app.services.vault import vault

SESSION_COOKIE = "finance_hub_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
OPEN_PATHS = {"/api/health", "/api/auth/status", "/api/auth/unlock", "/api/auth/setup"}
# The bank redirects here from its own site, so the session cookie is not sent. The
# request is authenticated by the one-time `state` value instead.
CALLBACK_PATHS = {
    "/api/enablebanking/callback",
    "/api/connections/enablebanking/callback",
}


def _hostname(netloc: str) -> str | None:
    try:
        return urlsplit(f"//{netloc}").hostname
    except ValueError:
        return None


def _is_foreign(headers: Headers) -> bool:
    origin = headers.get("origin")
    if origin is not None:
        same_origin = urlsplit(origin).netloc == headers.get("host")
        return not same_origin and origin != settings.frontend_origin
    return headers.get("sec-fetch-site") == "cross-site"


def session_token(headers: Headers) -> str | None:
    return cookie_parser(headers.get("cookie", "")).get(SESSION_COOKIE)


class RequestGuard:
    def __init__(self, app):
        self.app = app
        self.hosts = {"localhost", "127.0.0.1", "::1", urlsplit(settings.frontend_origin).hostname}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        refusal = self._refuse(scope["method"], scope["path"], Headers(scope=scope))
        if refusal is None:
            return await self.app(scope, receive, send)
        status, detail = refusal
        await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)

    def _refuse(self, method: str, path: str, headers: Headers) -> tuple[int, str] | None:
        if _hostname(headers.get("host", "")) not in self.hosts:
            return 400, "Unknown host name"
        if method not in SAFE_METHODS and _is_foreign(headers):
            return 403, "Requests from other websites are not allowed"
        if not path.startswith("/api/") or path in OPEN_PATHS or not vault.enabled:
            return None
        if path in CALLBACK_PATHS and vault.unlocked:
            return None
        if not vault.check_session(session_token(headers)):
            return 401, "Locked: enter your password"
        return None
