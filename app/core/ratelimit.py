"""Tiny in-memory rate limiter (single process). Use Redis/nginx limits if you scale out."""
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import settings
from app.core.errors import AppError

_hits: dict = defaultdict(deque)


def rate_limit(name: str, limit: int, window_seconds: int):
    def dep(request: Request):
        if settings.ENV == "test":
            return
        key = (name, request.client.host if request.client else "unknown")
        now = time.monotonic()
        q = _hits[key]
        while q and now - q[0] > window_seconds:
            q.popleft()
        if len(q) >= limit:
            raise AppError(429, "Too many requests, try again later", "rate_limited")
        q.append(now)

    return dep
