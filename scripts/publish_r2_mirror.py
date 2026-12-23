#!/usr/bin/env python3
"""Publish a signed update manifest and verified installer to a Cloudflare R2 mirror.

Safety model (offline-testable, standard library only):
- only the signed manifest and the size/SHA-256 verified ``Luma-Setup.exe`` are
  ever uploaded, and only under a dedicated prefix;
- the manifest signature is re-verified against pinned public keys before any
  network operation; a verification failure aborts mirror publishing;
- GitHub Releases remain the primary source; every skip/failure is reported as
  a warning and returns ``published=false`` so the workflow still publishes the
  GitHub-only manifest without a broken mirror link;
- usage is checked from an object listing before upload: per-object and total
  limits stop uploads, warning thresholds only warn;
- uploads retry with a bounded exponential backoff and never issue DELETE.
  Retention only plans the newest ``N`` successful versions; actual deletion is
  intentionally not implemented.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from link_downloader import update_manifest  # noqa: E402

DEFAULT_PREFIX = "releases"
DEFAULT_BUCKET = "luma-releases"
ALLOWED_BUCKET = "luma-releases"
R2_ENDPOINT_SUFFIX = ".r2.cloudflarestorage.com"
R2_PUBLIC_SUFFIX = ".r2.dev"
DEFAULT_MAX_OBJECT_BYTES = 300 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 1024 * 1024 * 1024
DEFAULT_WARN_RATIO = 0.8
DEFAULT_RETAIN_VERSIONS = 3
DEFAULT_UPLOAD_ATTEMPTS = 3
DEFAULT_RETRY_BASE_SECONDS = 1.0
DEFAULT_RETRY_MAX_SECONDS = 8.0
MAX_MANIFEST_BYTES = 512 * 1024
MAX_LIST_PAGES = 10
TRANSIENT_HTTP = frozenset({408, 425, 429, 500, 502, 503, 504})
_TAG_RE = re.compile(r"\Av(\d+)\.(\d+)\.(\d+)(?:-([A-Za-z0-9.-]+))?\Z")
_PREFIX_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_CHANNEL_RE = re.compile(r"\A(?:stable|test)\Z")
_MANIFEST_KEYS = ("stable.json", "test.json")


class MirrorSkip(RuntimeError):
    """Expected skip: keep GitHub publishing and report a warning."""


class R2TransportError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, transient: bool = True):
        super().__init__(message)
        self.status = status
        self.transient = transient


@dataclass(frozen=True)
class ObjectInfo:
    key: str
    size: int
    last_modified: str = ""
    storage_class: str = "STANDARD"


@dataclass(frozen=True)
class ObjectHead:
    key: str
    size: int
    metadata: dict[str, str] = field(default_factory=dict)
    storage_class: str = ""


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes = b""


class R2Transport(Protocol):
    def list_objects(self, prefix: str) -> list[ObjectInfo]: ...

    def head_object(self, key: str) -> ObjectHead | None: ...

    def put_object(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: dict[str, str],
        storage_class: str = "STANDARD",
    ) -> None: ...


@dataclass(frozen=True)
class R2Config:
    endpoint: str
    bucket: str
    access_key_id: str = field(repr=False)
    secret_access_key: str = field(repr=False)
    public_base_url: str
    prefix: str = DEFAULT_PREFIX
    max_object_bytes: int = DEFAULT_MAX_OBJECT_BYTES
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES
    warn_total_bytes: int | None = None
    retain_versions: int = DEFAULT_RETAIN_VERSIONS
    upload_attempts: int = DEFAULT_UPLOAD_ATTEMPTS
    retry_base_seconds: float = DEFAULT_RETRY_BASE_SECONDS
    retry_max_seconds: float = DEFAULT_RETRY_MAX_SECONDS
    timeout_seconds: float = 60.0

    @property
    def warn_threshold(self) -> int:
        if self.warn_total_bytes is not None:
            return self.warn_total_bytes
        return int(self.max_total_bytes * DEFAULT_WARN_RATIO)

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str],
        *,
        public_base_url: str,
        prefix: str | None = None,
    ) -> "R2Config":
        endpoint = str(env.get("LUMA_R2_ENDPOINT") or "").strip()
        bucket = str(env.get("LUMA_R2_BUCKET") or DEFAULT_BUCKET).strip()
        access_key = str(env.get("LUMA_R2_ACCESS_KEY_ID") or "").strip()
        secret_key = str(env.get("LUMA_R2_SECRET_ACCESS_KEY") or "").strip()
        base = str(public_base_url or env.get("LUMA_MIRROR_BASE_URL") or "").strip()
        if not (endpoint and access_key and secret_key):
            raise MirrorSkip("缺少 R2 凭据或 endpoint（LUMA_R2_ENDPOINT / LUMA_R2_ACCESS_KEY_ID / LUMA_R2_SECRET_ACCESS_KEY），已跳过镜像。")
        if not base:
            raise MirrorSkip("缺少 LUMA_MIRROR_BASE_URL，已跳过 R2 镜像。")
        prefix_value = str(prefix if prefix is not None else env.get("LUMA_R2_PREFIX") or DEFAULT_PREFIX).strip().strip("/")

        def _int(name: str, default: int) -> int:
            raw = str(env.get(name) or "").strip()
            if not raw:
                return default
            try:
                return int(raw)
            except ValueError as exc:
                raise MirrorSkip(f"{name} 不是有效整数，已跳过 R2 镜像。") from exc

        def _float(name: str, default: float) -> float:
            raw = str(env.get(name) or "").strip()
            if not raw:
                return default
            try:
                return float(raw)
            except ValueError as exc:
                raise MirrorSkip(f"{name} 不是有效数字，已跳过 R2 镜像。") from exc

        max_object = _int("LUMA_R2_MAX_OBJECT_BYTES", DEFAULT_MAX_OBJECT_BYTES)
        max_total = _int("LUMA_R2_MAX_TOTAL_BYTES", DEFAULT_MAX_TOTAL_BYTES)
        warn_raw = str(env.get("LUMA_R2_WARN_TOTAL_BYTES") or "").strip()
        if warn_raw:
            try:
                warn_total: int | None = int(warn_raw)
            except ValueError as exc:
                raise MirrorSkip("LUMA_R2_WARN_TOTAL_BYTES 不是有效整数，已跳过 R2 镜像。") from exc
        else:
            ratio = _float("LUMA_R2_WARN_RATIO", DEFAULT_WARN_RATIO)
            if not 0 < ratio <= 1:
                raise MirrorSkip("LUMA_R2_WARN_RATIO 必须在 (0, 1] 内，已跳过 R2 镜像。")
            warn_total = int(max_total * ratio)
        return cls(
            endpoint=endpoint,
            bucket=bucket,
            access_key_id=access_key,
            secret_access_key=secret_key,
            public_base_url=base,
            prefix=prefix_value,
            max_object_bytes=max_object,
            max_total_bytes=max_total,
            warn_total_bytes=warn_total,
            retain_versions=_int("LUMA_R2_RETAIN_VERSIONS", DEFAULT_RETAIN_VERSIONS),
            upload_attempts=_int("LUMA_R2_UPLOAD_ATTEMPTS", DEFAULT_UPLOAD_ATTEMPTS),
            retry_base_seconds=_float("LUMA_R2_RETRY_BASE_SECONDS", DEFAULT_RETRY_BASE_SECONDS),
            retry_max_seconds=_float("LUMA_R2_RETRY_MAX_SECONDS", DEFAULT_RETRY_MAX_SECONDS),
            timeout_seconds=_float("LUMA_R2_TIMEOUT_SECONDS", 60.0),
        )


@dataclass
class PublishResult:
    published: bool
    status: str
    warnings: list[str]
    uploaded_keys: list[str] = field(default_factory=list)
    retained_versions: list[str] = field(default_factory=list)
    stale_versions: list[str] = field(default_factory=list)
    reason: str = ""
    usage_bytes: int = 0


def _redact(text: str, *secrets: str) -> str:
    cleaned = str(text)
    for secret in secrets:
        value = str(secret or "")
        if value:
            cleaned = cleaned.replace(value, "[REDACTED]")
    return cleaned


def _validate_config(config: R2Config) -> None:
    if not config.endpoint.lower().startswith("https://"):
        raise MirrorSkip("LUMA_R2_ENDPOINT 必须使用 HTTPS，已跳过 R2 镜像。")
    try:
        endpoint = urllib.parse.urlsplit(config.endpoint)
        endpoint_port = endpoint.port
    except ValueError as exc:
        raise MirrorSkip("LUMA_R2_ENDPOINT 格式无效，已跳过 R2 镜像。") from exc
    endpoint_host = (endpoint.hostname or "").lower()
    if (
        not endpoint_host.endswith(R2_ENDPOINT_SUFFIX)
        or endpoint_host == R2_ENDPOINT_SUFFIX.lstrip(".")
        or endpoint.username
        or endpoint.password
        or endpoint.query
        or endpoint.fragment
        or endpoint.path not in ("", "/")
        or endpoint_port not in (None, 443)
    ):
        raise MirrorSkip("LUMA_R2_ENDPOINT 必须为 Cloudflare R2 S3 端点（https://<account_id>.r2.cloudflarestorage.com），已跳过 R2 镜像。")
    if config.bucket != ALLOWED_BUCKET:
        raise MirrorSkip(f"仅授权镜像到 {ALLOWED_BUCKET} 桶，已跳过 R2 镜像。")
    if not _PREFIX_RE.match(config.prefix):
        raise MirrorSkip("R2 专用前缀无效（只允许单段安全名称），已跳过 R2 镜像。")
    if config.prefix == "smoke":
        raise MirrorSkip("smoke 前缀保留给烟雾测试，发布镜像禁止使用，已跳过 R2 镜像。")
    try:
        base = urllib.parse.urlsplit(config.public_base_url)
        base_port = base.port
    except ValueError as exc:
        raise MirrorSkip("LUMA_MIRROR_BASE_URL 格式无效，已跳过 R2 镜像。") from exc
    base_host = (base.hostname or "").lower()
    if (
        base.scheme.lower() != "https"
        or not base_host.endswith(R2_PUBLIC_SUFFIX)
        or base_host == R2_PUBLIC_SUFFIX.lstrip(".")
        or base.username
        or base.password
        or base.query
        or base.fragment
        or base.path not in ("", "/")
        or base_port not in (None, 443)
    ):
        raise MirrorSkip("LUMA_MIRROR_BASE_URL 必须为 luma-releases 桶的无凭据 HTTPS r2.dev 根地址，已跳过 R2 镜像。")
    if config.max_object_bytes <= 0 or config.max_total_bytes <= 0:
        raise MirrorSkip("R2 用量上限必须为正数，已跳过 R2 镜像。")
    if config.warn_threshold <= 0 or config.warn_threshold > config.max_total_bytes:
        raise MirrorSkip("R2 用量预警阈值必须在 (0, 总上限] 内，已跳过 R2 镜像。")
    if not 1 <= config.retain_versions <= DEFAULT_RETAIN_VERSIONS:
        raise MirrorSkip("R2 保留版本数必须在 1 到 3 之间，已跳过 R2 镜像。")
    if not 1 <= config.upload_attempts <= 5:
        raise MirrorSkip("R2 上传重试次数必须在 1 到 5 之间，已跳过 R2 镜像。")
    if config.retry_base_seconds < 0 or config.retry_max_seconds < config.retry_base_seconds:
        raise MirrorSkip("R2 重试退避参数无效，已跳过 R2 镜像。")
    if config.timeout_seconds <= 0:
        raise MirrorSkip("R2 超时参数无效，已跳过 R2 镜像。")


def _tag_sort_key(tag: str) -> tuple[int, int, int, int, str]:
    match = _TAG_RE.match(tag)
    if not match:
        return (0, 0, 0, 0, "")
    major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
    prerelease = match.group(4)
    return (major, minor, patch, 1 if prerelease is None else 0, prerelease or "")


def _quote_key(key: str) -> str:
    return urllib.parse.quote(key, safe="/-_.~")


def _public_url(base: str, key: str) -> str:
    return base.rstrip("/") + "/" + _quote_key(key)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def sign_sigv4_request(
    *,
    method: str,
    canonical_uri: str,
    canonical_query: str,
    headers: Mapping[str, str],
    payload_hash: str,
    access_key_id: str,
    secret_access_key: str,
    amz_date: str,
    region: str = "auto",
    service: str = "s3",
) -> dict[str, str]:
    """Return headers with AWS Signature Version 4 for Cloudflare R2 S3 API."""
    date_stamp = amz_date[:8]
    normalized: dict[str, str] = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    normalized.setdefault("host", "")
    normalized.setdefault("x-amz-date", amz_date)
    normalized.setdefault("x-amz-content-sha256", payload_hash)
    names = sorted(normalized)
    canonical_headers = "".join(f"{name}:{normalized[name]}\n" for name in names)
    signed_headers = ";".join(names)
    canonical_request = "\n".join([
        method.upper(),
        canonical_uri,
        canonical_query,
        canonical_headers,
        signed_headers,
        payload_hash,
    ])
    scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        scope,
        _sha256_hex(canonical_request.encode("utf-8")),
    ])
    k_date = _hmac_sha256(("AWS4" + secret_access_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    k_signing = _hmac_sha256(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    normalized["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key_id}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return normalized


def _canonical_query(params: Mapping[str, str]) -> str:
    return "&".join(
        f"{urllib.parse.quote(str(k), safe='-_.~')}={urllib.parse.quote(str(v), safe='-_.~')}"
        for k, v in sorted(params.items())
    )


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so SigV4 headers are never forwarded to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _build_direct_opener() -> urllib.request.OpenerDirector:
    """Build an opener with proxies disabled and redirects refused."""
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirectHandler(),
    )


class SigV4Transport:
    """Minimal R2 S3 API transport: list, head, put only (no delete method)."""

    def __init__(
        self,
        config: R2Config,
        *,
        clock: Callable[[], datetime] | None = None,
        http: Callable[..., Any] | None = None,
    ):
        self._config = config
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._http = http or _build_direct_opener().open
        endpoint = urllib.parse.urlsplit(config.endpoint)
        self._scheme = endpoint.scheme
        self._host = endpoint.netloc
        self._base_path = endpoint.path.rstrip("/")

    def _request(
        self,
        method: str,
        *,
        key: str | None = None,
        query: Mapping[str, str] | None = None,
        body: bytes = b"",
        extra_headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        bucket = self._config.bucket
        path_parts = [self._base_path, bucket]
        if key is not None:
            path_parts.append(_quote_key(key))
        canonical_uri = "/" + "/".join(part.strip("/") for part in path_parts if part.strip("/"))
        if key is None:
            canonical_uri += "/"
        canonical_query = _canonical_query(query or {})
        url = f"{self._scheme}://{self._host}{canonical_uri}"
        if canonical_query:
            url += "?" + canonical_query
        amz_date = self._clock().astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        payload_hash = _sha256_hex(body)
        headers: dict[str, str] = {"host": self._host}
        for name, value in (extra_headers or {}).items():
            headers[name] = value
        signed = sign_sigv4_request(
            method=method,
            canonical_uri=canonical_uri,
            canonical_query=canonical_query,
            headers=headers,
            payload_hash=payload_hash,
            access_key_id=self._config.access_key_id,
            secret_access_key=self._config.secret_access_key,
            amz_date=amz_date,
        )
        request = urllib.request.Request(
            url,
            data=body if method in ("PUT", "POST") else None,
            headers=signed,
            method=method,
        )
        try:
            with self._http(request, timeout=self._config.timeout_seconds) as response:
                status = int(getattr(response, "status", None) or getattr(response, "code", 0) or 0)
                response_headers = {str(k).lower(): str(v) for k, v in (response.headers or {}).items()}
                data = b"" if method == "HEAD" else response.read()
                return HttpResponse(status=status, headers=response_headers, body=data)
        except urllib.error.HTTPError as exc:
            response_headers = {str(k).lower(): str(v) for k, v in (exc.headers or {}).items()}
            try:
                data = b"" if method == "HEAD" else exc.read()
            except Exception:
                data = b""
            return HttpResponse(status=int(exc.code), headers=response_headers, body=data)
        except Exception as exc:
            raise R2TransportError(f"R2 网络请求失败：{type(exc).__name__}", transient=True) from exc

    @staticmethod
    def _status_error(action: str, response: HttpResponse) -> R2TransportError:
        transient = response.status in TRANSIENT_HTTP or response.status == 0
        return R2TransportError(f"{action} 返回 HTTP {response.status}", status=response.status, transient=transient)

    def list_objects(self, prefix: str) -> list[ObjectInfo]:
        out: list[ObjectInfo] = []
        token = ""
        for _page in range(MAX_LIST_PAGES):
            query = {"list-type": "2", "prefix": prefix}
            if token:
                query["continuation-token"] = token
            response = self._request("GET", query=query)
            if response.status != 200:
                raise self._status_error("ListObjectsV2", response)
            try:
                root = ET.fromstring(response.body)
            except ET.ParseError as exc:
                raise R2TransportError("ListObjectsV2 响应不是有效 XML", transient=False) from exc
            for node in root:
                if not node.tag.endswith("Contents"):
                    continue
                key = size_text = modified = storage = ""
                for child in node:
                    if child.tag.endswith("Key"):
                        key = child.text or ""
                    elif child.tag.endswith("Size"):
                        size_text = child.text or ""
                    elif child.tag.endswith("LastModified"):
                        modified = child.text or ""
                    elif child.tag.endswith("StorageClass"):
                        storage = child.text or ""
                try:
                    size = int(size_text)
                except ValueError as exc:
                    raise R2TransportError("ListObjectsV2 返回的对象大小无效", transient=False) from exc
                out.append(ObjectInfo(key=key, size=size, last_modified=modified, storage_class=storage))
            truncated = False
            next_token = ""
            for node in root:
                if node.tag.endswith("IsTruncated"):
                    truncated = str(node.text or "").strip().lower() == "true"
                elif node.tag.endswith("NextContinuationToken"):
                    next_token = node.text or ""
            if not truncated:
                return out
            if not next_token:
                raise R2TransportError("ListObjectsV2 分页标记缺失，无法核实用量", transient=False)
            token = next_token
        raise R2TransportError("ListObjectsV2 分页超过上限，无法核实用量", transient=False)

    def head_object(self, key: str) -> ObjectHead | None:
        response = self._request("HEAD", key=key)
        if response.status == 404:
            return None
        if response.status != 200:
            raise self._status_error("HeadObject", response)
        raw_size = response.headers.get("content-length", "")
        try:
            size = int(raw_size)
        except ValueError as exc:
            raise R2TransportError("HeadObject 缺少有效 Content-Length", transient=False) from exc
        metadata: dict[str, str] = {}
        for name, value in response.headers.items():
            if name.startswith("x-amz-meta-"):
                metadata[name[len("x-amz-meta-"):].lower()] = value
        return ObjectHead(
            key=key,
            size=size,
            metadata=metadata,
            storage_class=response.headers.get("x-amz-storage-class", ""),
        )

    def put_object(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: dict[str, str],
        storage_class: str = "STANDARD",
    ) -> None:
        if storage_class != "STANDARD":
            raise MirrorSkip("仅允许标准存储（STANDARD），已跳过 R2 镜像。")
        headers: dict[str, str] = {
            "content-type": content_type,
            "x-amz-storage-class": "STANDARD",
        }
        for name, value in metadata.items():
            headers[f"x-amz-meta-{str(name).lower()}"] = str(value)
        response = self._request("PUT", key=key, body=data, extra_headers=headers)
        if response.status not in (200, 201, 204):
            raise self._status_error("PutObject", response)


def _retry(
    operation: str,
    action: Callable[[], Any],
    *,
    config: R2Config,
    sleep: Callable[[float], None],
    warnings: list[str],
) -> Any:
    last: R2TransportError | None = None
    for attempt in range(config.upload_attempts):
        try:
            return action()
        except Exception as exc:
            if isinstance(exc, R2TransportError):
                last = exc
            elif isinstance(exc, (OSError, TimeoutError)):
                last = R2TransportError(f"{operation} 网络错误：{type(exc).__name__}", transient=True)
            else:
                raise
            if not last.transient or attempt >= config.upload_attempts - 1:
                break
            delay = min(config.retry_max_seconds, config.retry_base_seconds * (2 ** attempt))
            warnings.append(f"{operation} 第 {attempt + 1} 次失败，等待 {delay:.2f}s 后重试：{last}")
            if delay > 0:
                sleep(delay)
    assert last is not None
    raise last


def _is_smoke_key(key: str) -> bool:
    return key.startswith("smoke/")


def _successful_versions(objects: Sequence[ObjectInfo], prefix: str) -> set[str]:
    keys = {obj.key for obj in objects}
    versions: set[str] = set()
    marker = prefix + "/"
    for obj in objects:
        if _is_smoke_key(obj.key):
            continue
        if not obj.key.startswith(marker):
            continue
        rest = obj.key[len(marker):]
        parts = rest.split("/")
        if len(parts) != 2 or parts[1] != "Luma-Setup.exe":
            continue
        tag = parts[0]
        if not _TAG_RE.match(tag):
            continue
        if any(f"{marker}{tag}/{name}" in keys for name in _MANIFEST_KEYS):
            versions.add(tag)
    return versions


def _inspect_objects(objects: Any, prefix: str) -> tuple[dict[str, ObjectInfo], int]:
    if not isinstance(objects, list):
        raise MirrorSkip("R2 用量列表格式异常，已跳过镜像。")
    marker = prefix + "/"
    total_usage = 0
    existing: dict[str, ObjectInfo] = {}
    for obj in objects:
        if not isinstance(obj, ObjectInfo) or not isinstance(obj.key, str):
            raise MirrorSkip("R2 用量列表包含无效条目，已跳过镜像。")
        if _is_smoke_key(obj.key) and prefix != "smoke":
            continue
        if not obj.key.startswith(marker) or "/../" in obj.key or obj.key.endswith("/.."):
            raise MirrorSkip("R2 用量列表包含专用前缀之外或越界的对象，已跳过镜像。")
        if not isinstance(obj.size, int) or isinstance(obj.size, bool) or obj.size < 0:
            raise MirrorSkip("R2 用量列表包含无效对象大小，已跳过镜像。")
        storage = str(obj.storage_class or "").strip().upper()
        if storage and storage != "STANDARD":
            raise MirrorSkip(f"专用前缀存在非标准存储对象 {obj.key}（{storage}），已跳过镜像。")
        total_usage += obj.size
        existing[obj.key] = obj
    return existing, total_usage


def preflight_mirror(
    config: R2Config,
    *,
    transport: R2Transport | None = None,
) -> PublishResult:
    """Read-only credential/config/usage check; never uploads or deletes."""
    warnings: list[str] = []
    try:
        _validate_config(config)
        r2 = transport if transport is not None else SigV4Transport(config)
        try:
            objects = r2.list_objects(config.prefix + "/")
        except Exception as exc:
            raise MirrorSkip(f"无法核实 R2 用量，已跳过预检：{exc}") from exc
        _existing, total_usage = _inspect_objects(objects, config.prefix)
        versions = _successful_versions(objects, config.prefix)
        ordered = sorted(versions, key=_tag_sort_key, reverse=True)
        retained = ordered[: config.retain_versions]
        stale = ordered[config.retain_versions:]
        if total_usage > config.max_total_bytes:
            warnings.append(
                f"R2 专用前缀当前用量 {total_usage} 字节已超过总上限 {config.max_total_bytes} 字节；上传将被阻止。"
            )
        elif total_usage >= config.warn_threshold:
            warnings.append(
                f"R2 用量预警：当前 {total_usage} 字节，预警阈值 {config.warn_threshold} 字节，"
                f"总上限 {config.max_total_bytes} 字节。"
            )
        if stale:
            warnings.append(
                f"专用前缀存在超出最近 {config.retain_versions} 个成功版本的旧版本 {', '.join(stale)}；"
                "按策略不执行实际删除，请人工核对清理。"
            )
        return PublishResult(
            published=False,
            status="preflight",
            warnings=warnings,
            retained_versions=retained,
            stale_versions=stale,
            reason="ok",
            usage_bytes=total_usage,
        )
    except MirrorSkip as exc:
        message = _redact(str(exc), config.access_key_id, config.secret_access_key)
        warnings.append(message)
        return PublishResult(published=False, status="skipped", warnings=warnings, reason=message)
    except Exception as exc:  # noqa: BLE001 - preflight must stay non-publishing
        message = _redact(
            f"R2 预检异常：{type(exc).__name__}: {exc}",
            config.access_key_id,
            config.secret_access_key,
        )
        warnings.append(message)
        return PublishResult(published=False, status="skipped", warnings=warnings, reason=message)


def publish_mirror(
    *,
    artifact_path: Path,
    manifest_path: Path,
    tag: str,
    channel: str,
    config: R2Config,
    trusted_keys: Mapping[str, str] | None = None,
    transport: R2Transport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> PublishResult:
    warnings: list[str] = []
    uploaded: list[str] = []
    retained: list[str] = []
    stale: list[str] = []

    def skipped(reason: str) -> PublishResult:
        safe_reason = _redact(reason, config.access_key_id, config.secret_access_key)
        warnings.append(safe_reason)
        return PublishResult(
            published=False,
            status="skipped",
            warnings=[_redact(item, config.access_key_id, config.secret_access_key) for item in warnings],
            uploaded_keys=uploaded,
            retained_versions=retained,
            stale_versions=stale,
            reason=safe_reason,
        )

    try:
        _validate_config(config)
        if not _TAG_RE.match(str(tag or "").strip()):
            raise MirrorSkip(f"无效的发布 tag：{tag!r}，已跳过 R2 镜像。")
        if not _CHANNEL_RE.match(str(channel or "").strip()):
            raise MirrorSkip(f"无效的更新渠道：{channel!r}，已跳过 R2 镜像。")
        tag = tag.strip()
        channel = channel.strip()
        manifest_file = Path(manifest_path)
        artifact_file = Path(artifact_path)
        if not manifest_file.is_file():
            raise MirrorSkip("找不到已签名更新清单，已跳过 R2 镜像。")
        if not artifact_file.is_file():
            raise MirrorSkip("找不到待镜像安装包，已跳过 R2 镜像。")
        manifest_bytes = manifest_file.read_bytes()
        if len(manifest_bytes) > MAX_MANIFEST_BYTES:
            raise MirrorSkip("更新清单体积异常，已跳过 R2 镜像。")
        try:
            manifest = json.loads(manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise MirrorSkip("更新清单不是有效 JSON，已跳过 R2 镜像。") from exc
        if not isinstance(manifest, dict):
            raise MirrorSkip("更新清单格式无效，已跳过 R2 镜像。")
        keys = dict(trusted_keys) if trusted_keys is not None else update_manifest.load_trusted_keys()
        try:
            info = update_manifest.verify_manifest(
                manifest,
                keys,
                current_version_code=0,
                expected_channel=channel,
                require_newer=True,
            )
        except update_manifest.ManifestError as exc:
            raise MirrorSkip(f"更新清单验签失败，已中止 R2 镜像发布：{exc}") from exc
        if info.version != tag.lstrip("v"):
            raise MirrorSkip(f"更新清单版本 {info.version} 与 tag {tag} 不一致，已跳过 R2 镜像。")
        try:
            update_manifest.verify_artifact_file(artifact_file, info)
        except update_manifest.ManifestError as exc:
            raise MirrorSkip(f"安装包大小或 SHA-256 校验失败，已拒绝镜像：{exc}") from exc
        if artifact_file.name != "Luma-Setup.exe":
            raise MirrorSkip("仅允许镜像 Luma-Setup.exe，已跳过 R2 镜像。")

        prefix = config.prefix
        installer_key = f"{prefix}/{tag}/Luma-Setup.exe"
        manifest_key = f"{prefix}/{tag}/{channel}.json"
        latest_key = f"{prefix}/{channel}.json"
        expected_url = _public_url(config.public_base_url, installer_key)
        if not any(mirror.url == expected_url for mirror in info.mirrors):
            raise MirrorSkip("已签名清单未包含当前 R2 镜像地址，已跳过 R2 镜像以避免发布不一致链接。")

        artifact_bytes = artifact_file.read_bytes()
        if _sha256_hex(artifact_bytes) != info.sha256 or len(artifact_bytes) != info.size:
            raise MirrorSkip("安装包读取后校验不一致，已拒绝镜像。")
        manifest_sha = _sha256_hex(manifest_bytes)
        if len(artifact_bytes) > config.max_object_bytes:
            raise MirrorSkip(
                f"安装包 {len(artifact_bytes)} 字节超过单对象上限 {config.max_object_bytes} 字节，已停止上传。"
            )
        if len(manifest_bytes) > config.max_object_bytes:
            raise MirrorSkip(
                f"更新清单 {len(manifest_bytes)} 字节超过单对象上限 {config.max_object_bytes} 字节，已停止上传。"
            )

        r2 = transport if transport is not None else SigV4Transport(config)
        try:
            objects = r2.list_objects(prefix + "/")
        except Exception as exc:
            raise MirrorSkip(f"无法核实 R2 用量，已跳过镜像：{exc}") from exc
        existing, total_usage = _inspect_objects(objects, prefix)
        marker = prefix + "/"

        existing_versions = _successful_versions(objects, prefix)
        tag_is_existing = tag in existing_versions
        existing_ordered = sorted(existing_versions, key=_tag_sort_key, reverse=True)
        retained = existing_ordered[: config.retain_versions]
        stale = existing_ordered[config.retain_versions:]
        if not tag_is_existing and len(existing_versions) >= config.retain_versions:
            stale_hint = f"（旧版本：{', '.join(stale)}）" if stale else ""
            raise MirrorSkip(
                f"专用前缀已有 {len(existing_versions)} 个成功版本，达到上限 {config.retain_versions}；"
                f"在写入前跳过新增版本 {tag}{stale_hint}，请人工清理旧版本后再发布，脚本不会自动删除。"
            )
        if tag_is_existing:
            if tag not in retained:
                raise MirrorSkip(
                    f"当前版本 {tag} 不在最近 {config.retain_versions} 个成功版本内，已跳过镜像。"
                )
        else:
            versions = existing_versions | {tag}
            ordered = sorted(versions, key=_tag_sort_key, reverse=True)
            retained = ordered[: config.retain_versions]
            stale = ordered[config.retain_versions:]
        if stale:
            warnings.append(
                f"专用前缀存在超出最近 {config.retain_versions} 个成功版本的旧版本 {', '.join(stale)}；"
                "按策略不执行实际删除，请人工核对清理。"
            )

        target_keys = (installer_key, manifest_key, latest_key)
        existing_target_bytes = sum(existing[key].size for key in target_keys if key in existing)
        new_bytes = len(artifact_bytes) + len(manifest_bytes) * 2
        projected_total = total_usage - existing_target_bytes + new_bytes
        if total_usage > config.max_total_bytes:
            raise MirrorSkip(
                f"R2 专用前缀当前用量 {total_usage} 字节已超过总上限 {config.max_total_bytes} 字节，已停止上传。"
            )
        if projected_total > config.max_total_bytes:
            raise MirrorSkip(
                f"本次上传后预计用量 {projected_total} 字节将超过总上限 {config.max_total_bytes} 字节，已停止上传。"
            )
        if total_usage >= config.warn_threshold or projected_total >= config.warn_threshold:
            warnings.append(
                f"R2 用量预警：当前 {total_usage} 字节，预计 {projected_total} 字节，"
                f"预警阈值 {config.warn_threshold} 字节，总上限 {config.max_total_bytes} 字节。"
            )

        def ensure_object(
            key: str,
            data: bytes,
            *,
            content_type: str,
            metadata: dict[str, str],
            allow_overwrite: bool,
        ) -> None:
            if not key.startswith(marker) or "/../" in key or key.startswith("/") or ".." in key.split("/"):
                raise MirrorSkip(f"拒绝写入专用前缀之外的 key：{key}")
            digest = _sha256_hex(data)
            if key in existing and not allow_overwrite:
                try:
                    head = _retry(
                        f"HEAD {key}",
                        lambda: r2.head_object(key),
                        config=config,
                        sleep=sleep,
                        warnings=warnings,
                    )
                except R2TransportError as exc:
                    raise MirrorSkip(f"无法核验已存在的 {key}，已跳过镜像：{exc}") from exc
                if head is not None:
                    storage = str(head.storage_class or "").strip().upper()
                    if storage and storage != "STANDARD":
                        raise MirrorSkip(f"已存在对象 {key} 不是标准存储，已跳过镜像。")
                    if head.size != len(data) or head.metadata.get("sha256", "").lower() != digest:
                        raise MirrorSkip(f"R2 已存在不同内容的 {key}，拒绝覆盖或删除，已跳过镜像。")
                    if key not in uploaded:
                        uploaded.append(key)
                    return
            try:
                _retry(
                    f"PUT {key}",
                    lambda: r2.put_object(
                        key,
                        data,
                        content_type=content_type,
                        metadata=metadata,
                        storage_class="STANDARD",
                    ),
                    config=config,
                    sleep=sleep,
                    warnings=warnings,
                )
            except R2TransportError as exc:
                raise MirrorSkip(f"上传 {key} 失败，已跳过 R2 镜像：{exc}") from exc
            try:
                head = _retry(
                    f"HEAD {key}",
                    lambda: r2.head_object(key),
                    config=config,
                    sleep=sleep,
                    warnings=warnings,
                )
            except R2TransportError as exc:
                raise MirrorSkip(f"上传后无法核验 {key}，已跳过 R2 镜像：{exc}") from exc
            if head is None:
                raise MirrorSkip(f"上传后未找到 {key}，已跳过 R2 镜像。")
            storage = str(head.storage_class or "").strip().upper()
            if storage and storage != "STANDARD":
                raise MirrorSkip(f"上传后的 {key} 不是标准存储（{storage}），已跳过镜像。")
            if head.size != len(data) or head.metadata.get("sha256", "").lower() != digest:
                raise MirrorSkip(f"上传后核验 {key} 的大小或 SHA-256 不一致，已跳过 R2 镜像。")
            if key not in uploaded:
                uploaded.append(key)

        ensure_object(
            installer_key,
            artifact_bytes,
            content_type="application/octet-stream",
            metadata={"sha256": info.sha256, "tag": tag, "channel": channel, "kind": "installer"},
            allow_overwrite=False,
        )
        ensure_object(
            manifest_key,
            manifest_bytes,
            content_type="application/json; charset=utf-8",
            metadata={"sha256": manifest_sha, "tag": tag, "channel": channel, "kind": "manifest"},
            allow_overwrite=False,
        )
        ensure_object(
            latest_key,
            manifest_bytes,
            content_type="application/json; charset=utf-8",
            metadata={"sha256": manifest_sha, "tag": tag, "channel": channel, "kind": "manifest"},
            allow_overwrite=True,
        )
        return PublishResult(
            published=True,
            status="published",
            warnings=[_redact(item, config.access_key_id, config.secret_access_key) for item in warnings],
            uploaded_keys=uploaded,
            retained_versions=retained,
            stale_versions=stale,
            reason="ok",
            usage_bytes=total_usage,
        )
    except MirrorSkip as exc:
        return skipped(str(exc))
    except Exception as exc:  # noqa: BLE001 - mirror must never block GitHub publishing
        return skipped(f"R2 镜像发布异常，已跳过：{type(exc).__name__}: {exc}")


def _write_github_output(path: str | None, published: bool) -> None:
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"published={'true' if published else 'false'}\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact")
    parser.add_argument("--manifest")
    parser.add_argument("--tag")
    parser.add_argument("--channel")
    parser.add_argument("--base-url", default=os.environ.get("LUMA_MIRROR_BASE_URL", ""))
    parser.add_argument("--prefix", default=None)
    parser.add_argument("--github-output", default="")
    parser.add_argument(
        "--preflight",
        action="store_true",
        help="只读核对配置、凭据格式与专用前缀用量（仅 ListObjectsV2），不上传不删除",
    )
    args = parser.parse_args(argv)
    if not args.preflight and not (args.artifact and args.manifest and args.tag and args.channel):
        parser.error("--artifact/--manifest/--tag/--channel are required unless --preflight")
    secrets = (
        os.environ.get("LUMA_R2_ACCESS_KEY_ID", ""),
        os.environ.get("LUMA_R2_SECRET_ACCESS_KEY", ""),
    )

    result: PublishResult
    try:
        config = R2Config.from_env(os.environ, public_base_url=args.base_url, prefix=args.prefix)
        if args.preflight:
            result = preflight_mirror(config)
        else:
            result = publish_mirror(
                artifact_path=Path(args.artifact),
                manifest_path=Path(args.manifest),
                tag=args.tag,
                channel=args.channel,
                config=config,
            )
    except MirrorSkip as exc:
        message = _redact(str(exc), *secrets)
        result = PublishResult(published=False, status="skipped", warnings=[message], reason=message)
    except Exception as exc:  # noqa: BLE001 - always keep GitHub release independent
        message = _redact(f"R2 镜像发布异常，已跳过：{type(exc).__name__}: {exc}", *secrets)
        result = PublishResult(published=False, status="skipped", warnings=[message], reason=message)
    for warning in result.warnings:
        print(f"Warning: {_redact(warning, *secrets)}", file=sys.stderr)
    if result.published:
        print(f"R2 mirror published: {', '.join(result.uploaded_keys)}")
    elif result.status == "preflight":
        retained = ", ".join(result.retained_versions) or "-"
        print(f"R2 preflight completed (read-only): usage={result.usage_bytes} bytes, retained={retained}")
    else:
        print(f"R2 mirror skipped: {_redact(result.reason, *secrets)}")
    _write_github_output(args.github_output, result.published)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
