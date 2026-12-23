"""Bounded parallel CDN speed probe for ranking mirror download URLs.

When a video exposes multiple mirror URLs (e.g., Bilibili official CDN nodes),
probing the first ``probe_bytes`` with a short deadline selects the fastest
reachable node.  Any probe error, timeout, or cancellation falls back cleanly
to the original order so downloads are never delayed or broken by ranking.

When no custom ``opener`` is supplied, requests pass through the shared
public-network boundary in :mod:`link_downloader.web_media`.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Iterable, MutableMapping
from urllib.parse import urlsplit

from . import web_media

KB = 1024
MB = 1024 * KB


def _default_opener(url: str, headers: dict[str, str], timeout: float) -> Any:
    _final, response = web_media.open_public(
        url,
        allow_query=True,
        accept=headers.get("Accept", "*/*"),
        page=False,
        allowed=lambda host: bool(host),
    )
    return response


def _close_quietly(obj: Any) -> None:
    closer = getattr(obj, "close", None)
    if callable(closer):
        try:
            closer()
        except Exception:  # noqa: BLE001 - best-effort cleanup on probe errors
            pass


def rank_urls(
    urls: Iterable[str],
    *,
    headers: dict[str, str] | None = None,
    opener: Callable[[str, dict[str, str]], Any] | None = None,
    probe_bytes: int = MB,
    timeout: float = 4.0,
    is_cancelled: Callable[[], bool] | None = None,
    known: MutableMapping[str, float] | None = None,
    max_workers: int = 4,
) -> list[str]:
    """Rank unique mirror URLs fastest-first using a bounded Range probe.

    ``known`` maps hostname -> measured bytes/sec.  When every candidate host
    is already cached in ``known``, no network probe is performed.
    """
    unique = list(dict.fromkeys(u for u in urls if isinstance(u, str) and u))
    if len(unique) <= 1:
        return unique
    if is_cancelled and is_cancelled():
        return unique

    hosts = [(urlsplit(u).hostname or "").lower() for u in unique]
    if known is not None and all(h in known for h in hosts):
        order = sorted(range(len(unique)), key=lambda i: (-known[hosts[i]], i))
        return [unique[i] for i in order]

    stop_event = threading.Event()
    use_opener = opener or (lambda u, h: _default_opener(u, h, timeout))

    def probe_one(index: int, url: str) -> tuple[int, str, float]:
        if stop_event.is_set() or (is_cancelled and is_cancelled()):
            return index, hosts[index], -1.0
        req_headers = dict(headers or {})
        req_headers["Range"] = f"bytes=0-{max(1, int(probe_bytes)) - 1}"
        started = time.monotonic()
        received = 0
        resp = None
        try:
            resp = use_opener(url, req_headers)
            while (
                received < probe_bytes
                and (time.monotonic() - started) < timeout
                and not stop_event.is_set()
            ):
                if is_cancelled and is_cancelled():
                    return index, hosts[index], -1.0
                chunk = resp.read(64 * KB)
                if not chunk:
                    break
                received += len(chunk)
        except Exception:  # noqa: BLE001 - failed probe sorts after healthy mirrors
            return index, hosts[index], -1.0
        finally:
            if resp is not None:
                _close_quietly(resp)
        elapsed = max(time.monotonic() - started, 1e-4)
        speed = (received / elapsed) if received > 0 else -1.0
        return index, hosts[index], speed

    scores: dict[int, float] = {i: -1.0 for i in range(len(unique))}
    workers = max(1, min(int(max_workers), len(unique)))
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(probe_one, idx, url) for idx, url in enumerate(unique)]
            for future in as_completed(futures, timeout=max(0.5, float(timeout) + 1.0)):
                idx, host, speed = future.result()
                scores[idx] = speed
                if known is not None and host and speed > 0:
                    known[host] = speed
    except Exception:  # noqa: BLE001 - ranking must never block or fail a download
        stop_event.set()

    # Preserve original relative order on ties (e.g., all probes failed).
    order = sorted(range(len(unique)), key=lambda i: (-scores[i], i))
    return [unique[i] for i in order]
