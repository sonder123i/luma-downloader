"""Comic domain errors with stable, user-actionable categories.

Error codes are shared vocabulary across the local importer, book builders,
source adapters and download runner.  Messages never contain credentials,
page URLs, cookies or temporary headers.
"""

from __future__ import annotations


class ComicError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False,
                 http_status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.http_status = http_status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "retryable": self.retryable}


# Error codes for M06/M07 classification and recovery hints.
NO_RESULTS = "no_results"
NETWORK_FAILED = "network_failed"
SEARCH_TIMEOUT = "search_timeout"
HTTP_FORBIDDEN = "http_403"
HTTP_RATE_LIMITED = "http_429"
SOURCE_UNAVAILABLE = "source_unavailable"
LOGIN_REQUIRED = "login_required"
NO_DOWNLOAD_PERMISSION = "download_forbidden"
CHAPTER_NOT_FOUND = "chapter_missing"
CHAPTER_IDENTITY_MISMATCH = "chapter_identity_mismatch"
CATALOG_INCOMPLETE = "catalog_incomplete"
CATALOG_UNAVAILABLE = "catalog_unavailable"
PAGE_LIST_INCOMPLETE = "missing_pages"
PAGE_STALE = "page_stale"
PAGE_INVALID = "page_invalid"
ARCHIVE_CHECK_FAILED = "archive_check_failed"
EMPTY_SELECTION = "empty_selection"
SOURCE_DISABLED = "source_disabled"
UNSUPPORTED_SOURCE = "unsupported_source"
CANCELLED = "cancelled"
PAUSED = "paused"


def classify_http_error(status: int, *, stage: str = "request") -> ComicError:
    if status == 404:
        return ComicError(CHAPTER_NOT_FOUND if stage == "chapter" else NO_RESULTS,
                          "未找到请求的内容，链接或章节可能已失效。")
    if status == 401:
        return ComicError(LOGIN_REQUIRED, "该来源需要登录后才能访问。", retryable=False)
    if status == 403:
        return ComicError(HTTP_FORBIDDEN, "来源拒绝了本次请求（HTTP 403），请稍后再试或检查访问权限。",
                          retryable=False, http_status=403)
    if status == 429:
        return ComicError(HTTP_RATE_LIMITED, "来源限流（HTTP 429），已暂停并按退避时间重试。",
                          retryable=True, http_status=429)
    if status in (408, 504):
        return ComicError(SEARCH_TIMEOUT if stage == "search" else NETWORK_FAILED,
                          "请求超时，请检查网络后重试。", retryable=True, http_status=status)
    if status >= 500:
        return ComicError(SOURCE_UNAVAILABLE, f"来源服务暂不可用（HTTP {status}），可稍后重试。",
                          retryable=True, http_status=status)
    return ComicError(SOURCE_UNAVAILABLE, f"来源返回异常状态（HTTP {status}）。", http_status=status)
