"""Bearer-token authentication for the HTTP MCP transport.

Each tier has its own secret (``NORTHWIND_TOKEN_READ`` / ``_WRITE`` / ``_SENSITIVE``). A token
grants exactly its tier, and never more than the server process is allowed to give
(``NORTHWIND_TIER`` is a ceiling). Without tokens configured, the HTTP server refuses to start.
"""
from __future__ import annotations

import hmac
import os
import secrets

TIERS = ("read", "write", "sensitive")


def token_env(tier: str) -> str:
    return f"NORTHWIND_TOKEN_{tier.upper()}"


def configured_tokens(environ=os.environ) -> dict[str, str]:
    """tier -> secret, for the tiers that have one."""
    return {t: environ[token_env(t)] for t in TIERS if environ.get(token_env(t))}


def ensure_tokens(environ=os.environ) -> dict[str, str]:
    """Fill in missing tokens with random ones (used when the API spawns its own servers)."""
    for t in TIERS:
        environ.setdefault(token_env(t), secrets.token_urlsafe(32))
    return configured_tokens(environ)


def tier_for_token(token: str, tokens: dict[str, str]) -> str | None:
    """Constant-time lookup of the tier a token belongs to."""
    found = None
    for tier, secret in tokens.items():
        if hmac.compare_digest(token.encode(), secret.encode()):
            found = tier
    return found


def bearer(header: str) -> str:
    scheme, _, value = header.partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def ceiling(tier: str, cap: str) -> str:
    return TIERS[min(TIERS.index(tier), TIERS.index(cap))]


class BearerMiddleware:
    """Pure ASGI middleware: 401 unless the request carries a valid token of any tier."""

    def __init__(self, app, tokens: dict[str, str]):
        self.app, self.tokens = app, tokens

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        if tier_for_token(bearer(headers.get("authorization", "")), self.tokens) is None:
            body = b'{"error":"missing or invalid bearer token"}'
            await send({"type": "http.response.start", "status": 401, "headers": [
                (b"content-type", b"application/json"), (b"www-authenticate", b"Bearer"),
                (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)
