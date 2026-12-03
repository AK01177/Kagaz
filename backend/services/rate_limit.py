"""Fixed-window request limits, shared across workers when Redis is configured."""
import hashlib
import logging
import threading
import time

from fastapi import HTTPException
from services.token_cache import get_redis

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_counts: dict[str, tuple[float, int]] = {}
_SCRIPT = """
for i, key in ipairs(KEYS) do
  if tonumber(redis.call('GET', key) or '0') >= tonumber(ARGV[i]) then return 0 end
end
for _, key in ipairs(KEYS) do
  if redis.call('INCR', key) == 1 then redis.call('EXPIRE', key, ARGV[#KEYS + 1]) end
end
return 1
"""


def check_limit(group: str, subjects: list[tuple[str, int]], window: int = 60) -> None:
    """Reject requests exceeding any bucket; no raw user IDs appear in Redis keys."""
    keys = [f"kagaz:limit:{group}:" + hashlib.sha256(value.encode()).hexdigest() for value, _ in subjects]
    try:
        client = get_redis()
        if client is not None:
            allowed = client.eval(_SCRIPT, len(keys), *keys, *(limit for _, limit in subjects), window)
            if not allowed:
                raise HTTPException(status_code=429, detail={"code": "RATE_LIMIT_EXCEEDED", "message": "Too many requests. Please try again later."}, headers={"Retry-After": str(window)})
            return
    except HTTPException:
        raise
    except Exception:
        logger.warning("Shared rate limiter unavailable; using per-process limits")

    now = time.monotonic()
    with _lock:
        # Remove expired buckets to prevent unbounded growth.
        for key, (expires, _) in list(_counts.items()):
            if expires <= now:
                del _counts[key]
        if any(_counts.get(key, (now + window, 0))[1] >= limit for key, (_, limit) in zip(keys, subjects)):
            raise HTTPException(status_code=429, detail={"code": "RATE_LIMIT_EXCEEDED", "message": "Too many requests. Please try again later."}, headers={"Retry-After": str(window)})
        for key in keys:
            expires, count = _counts.get(key, (now + window, 0))
            _counts[key] = (expires, count + 1)


def limit_processing(identity: dict) -> None:
    user, org = str(identity.get("sub") or ""), str(identity.get("organization_id") or "")
    if not user or not org:
        raise HTTPException(status_code=403, detail={"code": "MEMBERSHIP_REQUIRED", "message": "Active organization membership required."})
    check_limit("processing", [("user:" + user, 120), ("org:" + org, 600)])
