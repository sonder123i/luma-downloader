#!/usr/bin/env python3
"""One-shot 64 KiB R2 smoke test: unique smoke/ object, public read verification, local resume.

This script is intentionally separate from the release publisher. It:
- creates exactly one deterministic 64 KiB non-sensitive object under ``smoke/``;
- refuses to overwrite an existing object and has no delete operation;
- verifies public ``r2.dev`` reads with no credentials: full GET, Range 206 with
  Content-Range, and segmented reassembly with SHA-256;
- bounds public verification to 4 GET requests and local resume to 2 requests.

The upload command reads R2 credentials from the environment; verify/resume
never read or print credentials.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import publish_r2_mirror as r2  # noqa: E402

SMOKE_SIZE = 64 * 1024
SMOKE_PREFIX = "smoke"
SMOKE_FILENAME = "luma-r2-smoke-65536.bin"
MAX_PUBLIC_REQUESTS = 4
PUBLIC_TIMEOUT = 30
_RUN_ID_RE = re.compile(r"\A[0-9]{1,20}\Z")


class SmokeError(RuntimeError):
    pass


def _redact_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    for name in ("LUMA_R2_ACCESS_KEY_ID", "LUMA_R2_SECRET_ACCESS_KEY"):
        value = os.environ.get(name, "")
        if value:
            text = text.replace(value, "[REDACTED]")
    return text


def build_smoke_payload(size: int = SMOKE_SIZE) -> bytes:
    """Return deterministic, non-sensitive synthetic bytes of exactly ``size``."""
    if size <= 0:
        raise SmokeError("smoke size must be positive")
    out = bytearray()
    counter = 0
    while len(out) < size:
        out.extend(hashlib.sha256(f"luma-r2-smoke-v1:{counter}".encode("ascii")).digest())
        counter += 1
    return bytes(out[:size])


def smoke_key(run_id: str, run_attempt: str) -> str:
    rid = str(run_id).strip()
    attempt = str(run_attempt).strip()
    if not _RUN_ID_RE.match(rid) or not _RUN_ID_RE.match(attempt):
        raise SmokeError("run-id and run-attempt must be digits only")
    return f"{SMOKE_PREFIX}/run-{rid}-{attempt}/{SMOKE_FILENAME}"


def validate_public_base(base_url: str) -> str:
    raw = str(base_url or "").strip()
    try:
        parts = urllib.parse.urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise SmokeError("invalid public r2.dev base URL") from exc
    host = (parts.hostname or "").lower()
    if (
        parts.scheme.lower() != "https"
        or not host.endswith(r2.R2_PUBLIC_SUFFIX)
        or host == r2.R2_PUBLIC_SUFFIX.lstrip(".")
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in ("", "/")
        or port not in (None, 443)
    ):
        raise SmokeError("public base URL must be the https luma-releases r2.dev root")
    return raw.rstrip("/")


def public_url(base_url: str, key: str) -> str:
    return validate_public_base(base_url) + "/" + urllib.parse.quote(key, safe="/-_.~")


def build_upload_config(base_url: str) -> r2.R2Config:
    try:
        config = r2.R2Config.from_env(os.environ, public_base_url=base_url, prefix=SMOKE_PREFIX)
        r2._validate_config(config)
    except r2.MirrorSkip as exc:
        raise SmokeError(str(exc)) from exc
    return config


def upload_smoke(
    transport: Any,
    config: r2.R2Config,
    run_id: str,
    run_attempt: str,
    *,
    base_url: str | None = None,
) -> dict[str, Any]:
    key = smoke_key(run_id, run_attempt)
    if not key.startswith(SMOKE_PREFIX + "/") or ".." in key.split("/"):
        raise SmokeError("smoke key escaped the dedicated smoke/ prefix")
    payload = build_smoke_payload()
    digest = hashlib.sha256(payload).hexdigest()
    url = public_url(base_url or config.public_base_url, key)
    before = transport.head_object(key)
    if before is not None:
        raise SmokeError(f"smoke object already exists, refusing to overwrite: {key}")
    transport.put_object(
        key,
        payload,
        content_type="application/octet-stream",
        metadata={"sha256": digest, "kind": "smoke", "run_id": str(run_id)},
        storage_class="STANDARD",
    )
    after = transport.head_object(key)
    if after is None:
        raise SmokeError("uploaded smoke object missing on HEAD verification")
    storage = str(after.storage_class or "").strip().upper()
    if storage and storage != "STANDARD":
        raise SmokeError(f"smoke object is not STANDARD storage: {storage}")
    if after.size != SMOKE_SIZE or after.metadata.get("sha256", "").lower() != digest:
        raise SmokeError("uploaded smoke object size or SHA-256 mismatch")
    return {
        "key": key,
        "url": url,
        "size": SMOKE_SIZE,
        "sha256": digest,
        "storage_class": "STANDARD",
    }


class _FakeResponse:
    """Small response adapter used by offline tests and the interruption wrapper."""

    def __init__(self, status: int, headers: Mapping[str, str], body: bytes):
        self.status = status
        self.code = status
        self.headers = {str(k).lower(): str(v) for k, v in headers.items()}
        self._body = body
        self._pos = 0

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            end = len(self._body)
        else:
            end = min(len(self._body), self._pos + size)
        chunk = self._body[self._pos:end]
        self._pos = end
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _read_bounded(resp: Any, limit: int) -> bytes:
    out = bytearray()
    while len(out) <= limit:
        chunk = resp.read(min(64 * 1024, limit + 1 - len(out)))
        if not chunk:
            break
        out.extend(chunk)
        if len(out) > limit:
            raise SmokeError("public response exceeded bounded smoke size")
    return bytes(out)


def _public_get(opener: Callable[..., Any], url: str, *, range_header: str | None = None) -> tuple[int, dict[str, str], bytes]:
    headers = {"User-Agent": "LumaSmoke/1.0", "Accept-Encoding": "identity"}
    if range_header:
        headers["Range"] = range_header
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with opener(request, timeout=PUBLIC_TIMEOUT) as resp:
            status = int(getattr(resp, "status", None) or getattr(resp, "code", 0) or 0)
            response_headers = {str(k).lower(): str(v) for k, v in (resp.headers or {}).items()}
            body = _read_bounded(resp, SMOKE_SIZE)
            return status, response_headers, body
    except urllib.error.HTTPError as exc:
        raise SmokeError(f"public GET failed with HTTP {exc.code}") from exc
    except SmokeError:
        raise
    except Exception as exc:
        raise SmokeError(f"public GET failed: {type(exc).__name__}") from exc


def verify_smoke(
    opener: Callable[..., Any],
    base_url: str,
    run_id: str,
    run_attempt: str,
) -> dict[str, Any]:
    key = smoke_key(run_id, run_attempt)
    url = public_url(base_url, key)
    expected = build_smoke_payload()
    expected_sha = hashlib.sha256(expected).hexdigest()
    requests: list[dict[str, Any]] = []
    started = time.perf_counter()

    def get(range_header: str | None = None) -> tuple[int, dict[str, str], bytes]:
        if len(requests) >= MAX_PUBLIC_REQUESTS:
            raise SmokeError("public verification request budget exceeded")
        t0 = time.perf_counter()
        status, headers, body = _public_get(opener, url, range_header=range_header)
        requests.append({
            "range": range_header,
            "status": status,
            "content_range": headers.get("content-range", ""),
            "bytes": len(body),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        })
        return status, headers, body

    status, _headers, body = get()
    if status != 200:
        raise SmokeError(f"full public GET expected HTTP 200, got {status}")
    if len(body) != SMOKE_SIZE or hashlib.sha256(body).hexdigest() != expected_sha:
        raise SmokeError("full public GET size or SHA-256 mismatch")

    range_start, range_end = 1000, 4095
    status, headers, body = get(f"bytes={range_start}-{range_end}")
    expected_range = f"bytes {range_start}-{range_end}/{SMOKE_SIZE}"
    if status != 206:
        raise SmokeError(f"Range GET expected HTTP 206, got {status}")
    if headers.get("content-range", "").strip().lower() != expected_range.lower():
        raise SmokeError(f"Range GET Content-Range mismatch: {headers.get('content-range', '')!r}")
    if body != expected[range_start:range_end + 1]:
        raise SmokeError("Range GET payload mismatch")

    segments = [(0, SMOKE_SIZE // 2 - 1), (SMOKE_SIZE // 2, SMOKE_SIZE - 1)]
    parts: list[bytes] = []
    for start, end in segments:
        status, headers, body = get(f"bytes={start}-{end}")
        expected_segment_range = f"bytes {start}-{end}/{SMOKE_SIZE}"
        if status != 206:
            raise SmokeError(f"segmented Range GET expected HTTP 206, got {status}")
        if headers.get("content-range", "").strip().lower() != expected_segment_range.lower():
            raise SmokeError(f"segmented Range GET Content-Range mismatch: {headers.get('content-range', '')!r}")
        if len(body) != end - start + 1:
            raise SmokeError("segmented Range GET length mismatch")
        parts.append(body)
    reassembled = b"".join(parts)
    segmented_sha = hashlib.sha256(reassembled).hexdigest()
    if len(reassembled) != SMOKE_SIZE or segmented_sha != expected_sha or reassembled != expected:
        raise SmokeError("segmented reassembly SHA-256 mismatch")

    return {
        "key": key,
        "url": url,
        "size": SMOKE_SIZE,
        "sha256": expected_sha,
        "full_status": 200,
        "range_status": 206,
        "content_range": expected_range,
        "segmented_sha256": segmented_sha,
        "request_count": len(requests),
        "requests": requests,
        "total_elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def resume_with_updater(
    url: str,
    dest: Path,
    *,
    cut: int = 20000,
    max_attempts: int = 2,
    backoff: tuple[float, ...] = (0.2,),
    opener_factory: Callable[[], Callable[..., Any]] | None = None,
    validator: Callable[[str], Any] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Use the existing updater downloader with one simulated interruption."""
    from link_downloader.next_ui import updater_bridge

    parsed = urllib.parse.urlsplit(url)
    validate_public_base(f"{parsed.scheme}://{parsed.netloc}")
    if not parsed.path.startswith(f"/{SMOKE_PREFIX}/"):
        raise SmokeError("resume URL must be under the smoke/ prefix")
    if not 0 < cut < SMOKE_SIZE:
        raise SmokeError("cut must be within the smoke object")
    if max_attempts != 2:
        raise SmokeError("local resume test is limited to 2 attempts")
    real_open = opener_factory() if opener_factory is not None else r2._build_direct_opener().open
    requests: list[dict[str, Any]] = []

    class _InterruptingResponse:
        def __init__(self, inner: Any, limit: int):
            self._inner = inner
            self._limit = limit
            self._sent = 0
            self.status = getattr(inner, "status", None) or getattr(inner, "code", 0)
            self.code = self.status
            self.headers = inner.headers

        def read(self, size: int = -1) -> bytes:
            if self._sent >= self._limit:
                raise ConnectionResetError("simulated interruption for smoke resume test")
            amount = self._limit - self._sent
            if size is not None and size >= 0:
                amount = min(amount, size)
            chunk = self._inner.read(amount)
            self._sent += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            close = getattr(self._inner, "close", None)
            if close is not None:
                close()
            return False

    def opener(req: Any, timeout: int = 60):
        headers = {str(k).lower(): str(v) for k, v in req.header_items()}
        requests.append({"url": req.full_url, "headers": headers})
        if len(requests) > 2:
            raise SmokeError("local resume test request budget exceeded")
        response = real_open(req, timeout=timeout)
        if len(requests) == 1:
            return _InterruptingResponse(response, cut)
        return response

    sleeps: list[float] = []
    progress: list[int] = []
    started = time.perf_counter()
    updater_bridge._default_download(
        url,
        dest,
        SMOKE_SIZE,
        progress.append,
        opener=opener,
        validator=validator,
        sleep=sleeps.append if sleep is None else sleep,
        max_attempts=2,
        backoff=backoff,
    )
    data = dest.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if len(requests) != 2:
        raise SmokeError(f"expected 2 requests (interrupted + resume), got {len(requests)}")
    second_range = requests[1]["headers"].get("range", "")
    if second_range != f"bytes={cut}-":
        raise SmokeError(f"resume request did not send expected Range: {second_range!r}")
    if data != build_smoke_payload():
        raise SmokeError("resumed download payload or SHA-256 mismatch")
    return {
        "url": url,
        "size": len(data),
        "sha256": digest,
        "request_count": len(requests),
        "requests": [
            {"url": item["url"], "range": item["headers"].get("range", ""), "if_range": item["headers"].get("if-range", "")}
            for item in requests
        ],
        "sleeps": sleeps,
        "progress": progress,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def _append_summary(title: str, result: dict[str, Any]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = [
        f"## {title}",
        f"- URL: {result.get('url', '')}",
        f"- Size: {result.get('size', '')} bytes",
        f"- SHA-256: `{result.get('sha256', '')}`",
        f"- Request count: {result.get('request_count', 0)}",
        f"- Elapsed: {result.get('total_elapsed_ms', result.get('elapsed_ms', 0))} ms",
    ]
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    upload = sub.add_parser("upload")
    upload.add_argument("--run-id", required=True)
    upload.add_argument("--run-attempt", required=True)
    upload.add_argument("--base-url", default=os.environ.get("LUMA_MIRROR_BASE_URL", ""))

    verify = sub.add_parser("verify")
    verify.add_argument("--run-id", required=True)
    verify.add_argument("--run-attempt", required=True)
    verify.add_argument("--base-url", default=os.environ.get("LUMA_MIRROR_BASE_URL", ""))

    resume = sub.add_parser("resume")
    resume.add_argument("--url", required=True)
    resume.add_argument("--cut", type=int, default=20000)

    args = parser.parse_args(argv)
    try:
        if args.command == "upload":
            base = args.base_url.strip()
            if not base:
                raise SmokeError("missing LUMA_MIRROR_BASE_URL")
            config = build_upload_config(base)
            transport = r2.SigV4Transport(config)
            result = upload_smoke(transport, config, args.run_id, args.run_attempt, base_url=base)
            result["request_count"] = 3  # HEAD precheck + PUT + HEAD verify
            result["elapsed_ms"] = None
            print(json.dumps(result, ensure_ascii=False))
            _append_summary("R2 smoke upload", result)
            return 0
        if args.command == "verify":
            base = args.base_url.strip()
            if not base:
                raise SmokeError("missing LUMA_MIRROR_BASE_URL")
            opener = r2._build_direct_opener().open
            result = verify_smoke(opener, base, args.run_id, args.run_attempt)
            print(json.dumps(result, ensure_ascii=False))
            _append_summary("R2 smoke public verification", result)
            return 0
        if args.command == "resume":
            with tempfile.TemporaryDirectory(prefix="luma-r2-smoke-resume-") as tmp:
                dest = Path(tmp) / "luma-r2-smoke.bin"
                result = resume_with_updater(args.url, dest, cut=args.cut)
            print(json.dumps(result, ensure_ascii=False))
            _append_summary("R2 smoke local updater resume", result)
            return 0
        raise SmokeError(f"unknown command: {args.command}")
    except (SmokeError, r2.MirrorSkip) as exc:
        print(f"R2 smoke failed: {_redact_error(exc)}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - avoid traceback leaking local state
        print(f"R2 smoke failed: {_redact_error(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
