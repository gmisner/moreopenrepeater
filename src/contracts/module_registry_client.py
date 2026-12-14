"""POST a module lifecycle announce to the API-owned registry (#221 / #230).

Stdlib only so optional module processes do not need httpx. Bounded timeout;
failures are reported to the caller and must not block module startup or touch
radio paths.
"""
from __future__ import annotations

import urllib.error
import urllib.request
from typing import Callable, Optional

from .manifest import ModuleAnnounce

DEFAULT_TIMEOUT_S = 2.0
MAX_BODY = 64 * 1024


def post_module_announce(
    url: str,
    announce: ModuleAnnounce,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    opener: Optional[Callable[..., object]] = None,
) -> bool:
    """Send ``module.announce`` JSON to the registry URL. Returns True on HTTP 2xx."""
    target = (url or "").strip()
    if not target:
        return False
    body = announce.model_dump_json().encode("utf-8")
    if len(body) > MAX_BODY:
        return False
    request = urllib.request.Request(
        target,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(request, timeout=timeout_s) as response:  # type: ignore[call-arg, union-attr]
            status = getattr(response, "status", None) or response.getcode()  # type: ignore[union-attr]
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, ValueError):
        return False
    return 200 <= int(status) < 300
